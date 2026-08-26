# Scanline — ID / License OCR Reader

Upload a photo or PDF of a **national ID** or a **driver's license** — front
only, or front and back — and get back structured fields: name, ID or license
number, dates, class, address, each tagged with how confidently and *how* it
was found, and which side it came from.

- `backend/` — Django + Django REST Framework + pytesseract + OpenCV
- `frontend/` — Next.js (App Router) + TypeScript + Tailwind v4

Prototype scope: no auth, synchronous processing, local dev only.

## How it reads a document

1. PDFs are rendered to images with PyMuPDF (every page, at 200 dpi); images
   are EXIF-rotated and normalized to RGB.
2. Each page is deskewed and adaptively binarized (OpenCV), then read by
   tesseract into positioned text lines.
3. A per-document-type parser maps those lines to fields, anchoring on
   labels ("ID No:", "Expiry:") and falling back to regex when no label is
   found.
4. Every page of every side is parsed **independently**, then the results are
   merged field by field. Concatenating the images first would break the
   y-coordinate lookups the label matcher depends on.

### How sides are merged

The front is required; the back is optional and typically carries the address,
issue date, or class panel. For each field the best reading wins, where
"best" ranks **match quality above confidence** — a labelled value beats a
higher-confidence regex guess, because that regex can match any 6-16 character
token. Ties go to the front. Each field reports the `side` it came from, and
a field found on neither side comes back explicitly empty.

A multi-page PDF is merged the same way, since a two-page PDF of an ID is
usually just its two sides in one file.

Each field comes back as `{ value, confidence, matched_by }`. **`matched_by`
matters as much as the score**: `keyword` means the value sat next to a
recognised label, while `pattern` means a document-wide regex guessed it. The
fallback for ID and license numbers is `[A-Z0-9]{6,16}`, which will happily
match a word like `REPUBLIC` at 90%+ confidence. The UI surfaces this as an
amber *Unverified* badge — trust the badge over the percentage.

## How readings are stored

Three tables, with the rows as the single source of truth:

| Table | One row per | Holds |
|---|---|---|
| `Scan` | uploaded document | files, document type, status |
| `ExtractionRun` | (scan, engine) | engine, status, confidence, timing |
| `ScanReading` | image read in a run (side + page) | the raw OCR text of that image |
| `ScanField` | field of interest per run | value, confidence, `matched_by`, `side` |

`ScanField` is unique on `(run, key)` and indexed on `(key, value)` and
`(key, matched_by)`, so the readings are queryable directly:

```python
ScanField.objects.filter(key="id_number", value="CM12345678AB9C")   # who is this?
ScanField.objects.filter(key="expiry_date", side="back").count()    # what's on the back?
ScanField.objects.filter(key="id_number", matched_by="pattern")     # what was guessed?
```

That last one matters: it measures how often a field was guessed by regex
rather than read from a label, which is the main quality signal this pipeline
produces.

`Scan.overall_confidence` folds three signals together — per-value OCR
confidence, match quality (a `pattern` hit is weighted at 0.35 of a `keyword`
hit), and coverage across every expected field. It is a read-quality score,
not a mean OCR confidence. Averaging only the fields that matched, as this
once did, let a scan that found three pieces of garbage outscore one that
found five good values.

Every field the parser knows about gets a row whether or not it was found, so
a missing value is recorded as an explicit `value=NULL` rather than an absent
key. All three tables are browsable in the Django admin, and `ScanField` is
searchable across every scan.

The API still returns `extracted_fields` as a keyed object and `raw_ocr_text`
as one string — both are derived from these rows at serialization time, so the
contract is unchanged.

## OCR engines

The engine is pluggable. Every engine takes a normalized RGB PIL image and
returns the same line list the parsers consume:

```python
[{"text": str, "confidence": float, "bbox": [[x, y] * 4]}, ...]
```

| Engine | Where it runs | Notes |
|---|---|---|
| `tesseract` | everywhere | The default. Needs the `tesseract` binary on PATH. |
| `paddle` | container only | PP-OCRv5/v6 detection + recognition. |

A third reader, `glm`, does **not** implement this contract and lives in a
separate app — see [Vision-language reading](#vision-language-reading) below.

**Each engine does its own preprocessing**, and that is deliberate. Tesseract
wants the deskewed, binarized bitmap from `preprocess_for_ocr`; PaddleOCR's
detector is trained on natural colour images and binarizing hurts it. Sharing
one preprocessing step would quietly bias any comparison between them.

### Why PaddleOCR is container-only

`paddlepaddle` has no macOS x86_64 wheel — the project supports only Apple
Silicon on macOS, and this is an Intel Mac. It therefore lives in
`requirements-paddle.txt`, installed only in the image, and the registry
raises `EngineUnavailable` rather than failing to import. Tests guard on
`engine_available("paddle")`, so the host suite stays green while the
container exercises both engines.

```bash
docker compose exec backend python manage.py reextract --engine paddle
```

### Running PaddleOCR without getting OOM-killed

PaddleOCR's memory grows as it processes documents and Docker Desktop will
kill the container part-way through a large sweep (`OOMKilled=true`,
`Killed` in the log). Chunk it — each fresh process releases the models:

```bash
for i in $(seq 1 10); do
  docker compose exec -T backend python manage.py reextract --engine paddle --limit 4
done
```

Without `--force`, each run skips documents that engine has already read, so
repeating the command simply advances. Interrupted runs leave a `pending`
row; delete those before resuming or they are skipped as already-done.

Two more things that bite on CPU:

* `enable_mkldnn=False` is set deliberately — paddlepaddle 3.3 CPU crashes in
  the text-detection model with `ConvertPirAttribute2RuntimeAttribute not
  support` when oneDNN is active. It runs without it, but slower, so **treat
  the timing column as pessimistic for Paddle**, not as a deployment number.
* Model load costs roughly a minute per process, so smaller chunks trade
  wall-clock for reliability.

### Comparing engines

`reextract` re-reads documents **already on disk**, so every engine sees
byte-identical input. Re-uploading would compare the engines *and* whatever
differed between uploads.

```bash
docker compose exec backend python manage.py evaluate --compare
```

Results are stored per `ExtractionRun` — one row per (scan, engine) holding
that engine's fields, readings, confidence and timing. `Scan` keeps only what
belongs to the document itself; `overall_confidence` and `processing_time_ms`
are derived from `primary_run()` so the API shape is unchanged.

## Vision-language reading

The engines above read a document as *positioned words* and infer fields from
geometry: find a label, take the value beside or below it. That fails on the
documents this project actually gets — when a label is printed over a security
pattern, Tesseract cannot read it, and the parser falls back to a
document-wide `[A-Z0-9]{6,16}` that happily returns `REPUBLIC` as an ID number.

The `vision` app takes the other approach: a vision-language model
([GLM-OCR](docs/glm-ocr.md), 0.9B, served on Modal) returns the page as
markdown carrying structure the geometry model has nowhere to put — explicit
`Label: value` pairs, and an intact machine-readable zone.

It is a **separate Django app**, not a third engine, because the reader
contract is genuinely different:

```python
scans.ocr.engines.run(image)   -> [{"text", "confidence", "bbox"}, ...]
vision.readers.read_page(image) -> PageRead(markdown, tokens, confidence, latency)
```

Flattening markdown into a line list at the transport layer would discard the
pairing and the MRZ — the two things the module exists to capture. Image
handling, the keyword parsers, the merge rules and the provenance vocabulary
are all reused from `scans` rather than reimplemented.

### The quality ranking

Both pipelines share one `matched_by` vocabulary (`QUALITY_RANK` in
`scans/ocr/merge.py`), and the vision reader can reach two tiers the classical
one cannot:

| Tier | Meaning |
|---|---|
| `mrz` | Read from the machine-readable zone with its ICAO check digit validated. The only claim in this project backed by arithmetic rather than proximity. |
| `label` | The model returned an explicit label/value pair, rather than us inferring one from position. |
| `keyword` | Found next to a recognised label by the classical parsers. |
| `pattern` | An unanchored regex swept the whole document. The weakest claim. |

A value whose check digit fails is **never** emitted. `mrz` is the top tier;
letting a failed check reach it would launder a bad read into the most trusted
thing on the screen.

### Setting it up

Nothing is required: with `GLM_OCR_URL` unset the reader reports itself
unavailable, `GET /api/engines/` says why, and the UI disables the option —
exactly as PaddleOCR does when its wheel is missing.

To enable it, deploy the endpoint to your own Modal account
([`infra/glm-ocr/README.md`](infra/glm-ocr/README.md)) and set `GLM_OCR_URL`
and `GLM_OCR_API_KEY` in `backend/.env`. Note that this provisions a GPU and
costs real money — every page is a separate paid request, which is why
`GLM_OCR_MAX_PAGES` and `GLM_OCR_MAX_EDGE_PX` exist.

`docs/glm-ocr.md` covers the model's prompt contract, cold-start behaviour,
auth model, cost envelope, and failure modes. `backend/vision/AGENTS.md` covers
the module's internals.

## Measuring accuracy

Extraction quality is measured against human-verified ground truth, not
against the confidence the engine reports about itself.

```bash
python manage.py import_ground_truth    # load labels from scans/fixtures/ground_truth.json
python manage.py evaluate               # score stored readings against them
python manage.py evaluate --source kenya --verbose
```

Ground truth is keyed by **source filename** (and `front+back` for two-sided
scans), so one label set covers every re-upload of the same document. A field
genuinely not printed on a document is labelled `""` — "the correct answer is
nothing" is a different claim from "not labelled yet".

Each field is scored into one of six outcomes. Five are self-explanatory;
`spurious` is the one to watch:

| Outcome | Meaning |
|---|---|
| `exact` / `normalized` | correct (normalized ignores case, spacing, date separators) |
| `correct_absent` | the field is not on the document and nothing was read |
| `missed` | the field is on the document and nothing was read |
| `wrong` | a value was read, but not the right one |
| **`spurious`** | **a value was read that is not on the document at all** |

`spurious` is tracked separately because it is the most dangerous failure: it
looks like a successful read. The regex fallback returning `REPUBLIC` as an ID
number is this failure mode.

### Current baseline (Tesseract + keyword/regex parsers)

| Corpus | Accuracy |
|---|---|
| Synthetic fixtures | **100%** |
| Real Ugandan national ID | **67%** (ID number wrong) |
| Real Kenyan driving licence | **17%** |

The synthetic number is why this must be measured on real documents: the
fixtures are generated with the labels the parser looks for, so they test the
parser against its own assumptions. On a real Kenyan licence every extracted
field is wrong — including `expiry_date`, which picks up the date of birth.

Notably the raw OCR *does* contain the right values. The character
recognition is not the bottleneck; layout-free field extraction is.

### Where uploaded files live

`MEDIA_ROOT` is `backend/media/`, and `docker-compose.yml` bind-mounts
`./backend` whole — so Docker runs and local `runserver` runs write uploads to
the **same** directory.

Do not add a named volume for `/app/media`. It shadows that bind mount, and
because `db.sqlite3` arrives through the bind mount either way, the two setups
would share one database while writing files to two different stores. The
result is rows pointing at files that exist in only one of them.

Tests use a throwaway `MEDIA_ROOT` via `IsolatedMediaMixin`
(`scans/tests/support.py`). Django does not isolate `MEDIA_ROOT` by default,
so without it every upload test leaves its file in the real corpus directory.
Apply the mixin to any test class that posts a file.

### Re-scoring without re-running OCR

Because readings live in `ScanField` rather than a JSON blob, the scoring
formula can change and the whole corpus be re-scored from stored rows:

```bash
python manage.py rescore --dry-run
```

## Quick start (no Docker)

**Backend**

```bash
cd backend && python3 -m venv venv && source venv/bin/activate && pip install -r requirements.txt
```

Then configure and run it:

```bash
cp .env.example .env   # set DJANGO_SECRET_KEY to a real random value
python manage.py migrate
python manage.py runserver 8034
```

Requires the **tesseract binary** on your PATH (`brew install tesseract`, or
`apt-get install tesseract-ocr`). `pytesseract` is only a wrapper; without
the binary every scan fails with `TesseractNotFoundError`.

**Frontend**

```bash
cd frontend && npm install && cp .env.example .env.local && npm run dev
```

Open http://localhost:3034. The backend must be running at whatever
`NEXT_PUBLIC_API_BASE_URL` points to (default `http://localhost:8034`).

If you serve the frontend on any other port, set `CORS_ALLOWED_ORIGINS` for
the backend to match — it defaults to `http://localhost:3034` only.

## Quick start (Docker)

```bash
docker compose up --build
```

Frontend at http://localhost:3034, backend API at http://localhost:8034.
Uploaded documents persist in a named volume across rebuilds.

## API

All endpoints are public — there is no authentication.

| Method | Path | Notes |
|---|---|---|
| `GET` | `/api/engines/` | Every way this deployment can read a document, available or not. Each entry names the `route` to post to, so the upload form has one source of truth. |
| `POST` | `/api/scans/` | `multipart/form-data` only. Fields: `file` (front, required), `back_file` (optional), `document_type` (`national_id` \| `drivers_license`). Returns `201` with the finished scan. |
| `GET` | `/api/scans/` | Paginated, 20 per page, newest first. |
| `GET` | `/api/scans/{id}/` | One scan. |
| `POST` | `/api/vision/reads/` | Same fields, plus optional `reader`. Returns `201` with a **superset** of the scan shape: also `mrz`, `raw_markdown`, and token counts. |
| `GET` | `/api/vision/reads/` | Paginated, newest first. |
| `GET` | `/api/vision/reads/{id}/` | One read. |
| `POST` | `/api/vision/readers/{name}/wake/` | Boots a sleeping GPU reader. Fired when the engine is selected, so the cold start overlaps with choosing files. Never fails the caller. |

OCR runs **inline** in the POST — there is no job queue and nothing to poll.
A scan typically takes 1–2s once warm; the first request after boot is slower
while OpenCV and tesseract load.

Accepted uploads: `jpg`, `jpeg`, `png`, `webp`, `bmp`, `tif`, `tiff`, `pdf`,
up to 10 MB per side. Anything else is rejected with a `400`. Both sides are
validated by the same rules, and errors name the offending field (`file` or
`back_file`).

Each entry in `extracted_fields` looks like:

```json
{ "value": "12 KAMPALA ROAD", "confidence": 0.95, "matched_by": "keyword", "side": "back" }
```

Vision reads add `disagrees_with_mrz` — the printed value contradicts a
check-digit-verified one, which is a misread or a document whose two faces do
not match.

Errors come back as `{"error", "message", "scan_id"}` (or `read_id` on the
vision endpoints) — `400` for a document we could not read (corrupt or
encrypted PDF, unreadable image), `500` for an unexpected failure. Vision reads
add `503` for a reader that is unconfigured or asleep and `504` for a timeout.
The row is saved either way, so the id always points at a record.

## Running tests

```bash
cd backend && source venv/bin/activate && python manage.py test scans vision
```

Covers the parser layer against fixture OCR output, the preprocessing and PDF
modules, and the API's validation and error paths. The engine test needs the
tesseract binary; everything else is deterministic without it.

The `vision` suite never touches a GPU, a network, or a key: `glm.read_page`
is stubbed with recorded markdown, which exercises the whole extraction stack,
and the transport is tested separately against `httpx.MockTransport` with the
retry sleeps patched out. MRZ decoding is checked against ICAO 9303's own
reference specimens — a decoder tested against an MRZ this project generated
would only prove it agrees with itself.

The frontend has no test framework — it is gated on type-checking and build:

```bash
cd frontend && npx tsc --noEmit && npm run build
```

## Out of scope

Auth, cloud deployment, a background job queue, persisting edited fields
(corrections are client-side only — there is no `PATCH` endpoint), automatic
document-type detection, document types beyond national ID and driver's
license, and non-English OCR.

To add a document type: write a parser in `backend/scans/ocr/parsers/`,
register it in that package's `PARSERS` map, and add an entry to
`DOCUMENT_SPECS` in `frontend/src/lib/document-specs.ts`.
