# Scanline — ID / License OCR Reader

Upload a photo or PDF of a **national ID** or a **driver's license** — front
only, or front and back — and get back structured fields: name, ID or license
number, dates, class, address, each tagged with how confidently and *how* it
was found, and which side it came from.

- `backend/` — Django + Django REST Framework + pytesseract + OpenCV
- `frontend/` — Next.js (App Router) + TypeScript + Tailwind v4

Prototype scope: token/session authentication, synchronous processing, local
dev only.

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
| `Scan` | uploaded document | files, document type, status, overall confidence, timings |
| `ScanReading` | image actually read (side + page) | the raw OCR text of that image |
| `ScanField` | field of interest per scan | value, confidence, `matched_by`, `side` |

`ScanField` is unique on `(scan, key)` and indexed on `(key, value)` and
`(key, matched_by)`, so the readings are queryable directly:

```python
ScanField.objects.filter(key="id_number", value="CM12345678AB9C")   # who is this?
ScanField.objects.filter(key="expiry_date", side="back").count()    # what's on the back?
ScanField.objects.filter(key="id_number", matched_by="pattern")     # what was guessed?
```

That last one matters: it measures how often a field was guessed by regex
rather than read from a label, which is the main quality signal this pipeline
produces.

Every field the parser knows about gets a row whether or not it was found, so
a missing value is recorded as an explicit `value=NULL` rather than an absent
key. All three tables are browsable in the Django admin, and `ScanField` is
searchable across every scan.

The API still returns `extracted_fields` as a keyed object and `raw_ocr_text`
as one string — both are derived from these rows at serialization time, so the
contract is unchanged.

## Quick start (no Docker)

**Backend**

```bash
cd backend && python3 -m venv venv && source venv/bin/activate && pip install -r requirements.txt
```

Then configure and run it:

```bash
cp .env.example .env   # set DJANGO_SECRET_KEY to a real random value
python -c "import secrets; print(secrets.token_urlsafe(50))"
python manage.py migrate
python manage.py createsuperuser
python manage.py drf_create_token <username>
python manage.py runserver 8034
```

Requires the **tesseract binary** on your PATH (`brew install tesseract`, or
`apt-get install tesseract-ocr`). `pytesseract` is only a wrapper; without
the binary every scan fails with `TesseractNotFoundError`.

Copy the generated random value into `DJANGO_SECRET_KEY`. API clients must
send the generated token as `Authorization: Token <token>`. Browser sessions
authenticated through the Django admin also work.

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

All endpoints require authentication. Non-staff users can only list, retrieve,
and download scans they created; staff users can access every scan.

| Method | Path | Notes |
|---|---|---|
| `POST` | `/api/scans/` | `multipart/form-data` only. Fields: `file` (front, required), `back_file` (optional), `document_type` (`national_id` \| `drivers_license`). Returns `201` with the finished scan. |
| `GET` | `/api/scans/` | Paginated, 20 per page, newest first. |
| `GET` | `/api/scans/{id}/` | One scan. |
| `GET` | `/api/scans/{id}/front-file/` | Authenticated download of the front file. |
| `GET` | `/api/scans/{id}/back-file/` | Authenticated download of the back file. |

OCR runs **inline** in the POST — there is no job queue and nothing to poll.
A scan typically takes 1–2s once warm; the first request after boot is slower
while OpenCV and tesseract load.

Accepted uploads: `jpg`, `jpeg`, `png`, `webp`, `bmp`, `tif`, `tiff`, `pdf`,
up to 10 MB per side. File contents must match their extension. Images are
limited to 25 megapixels, and PDFs to four pages with the same rendered-pixel
limit per page. Anything else is rejected with a `400`. Both sides are
validated by the same rules, and errors name the offending field (`file` or
`back_file`).

Each entry in `extracted_fields` looks like:

```json
{ "value": "12 KAMPALA ROAD", "confidence": 0.95, "matched_by": "keyword", "side": "back" }
```

Errors come back as `{"error", "message", "scan_id"}` — `400` for a document
we could not read (corrupt or encrypted PDF, unreadable image), `500` for an
unexpected failure. The scan row is saved either way, so `scan_id` always
points at a record.

## Running tests

```bash
cd backend && source venv/bin/activate && python manage.py test scans
```

Covers the parser layer against fixture OCR output, the preprocessing and PDF
modules, and the API's validation and error paths. The engine test needs the
tesseract binary; everything else is deterministic without it.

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
