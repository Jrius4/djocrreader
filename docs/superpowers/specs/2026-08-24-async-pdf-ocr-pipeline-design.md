# Async PDF/Image OCR Pipeline — Design

Date: 2026-08-24
Status: Approved by user, pending implementation plan.

## Problem

The `scans` app currently processes every upload synchronously inside
`ScanViewSet.create()`: PIL loads the file, PaddleOCR (a lazily-loaded
singleton) runs OCR, and a keyword/regex parser layer extracts fields —
all within the HTTP request/response cycle. This has two limitations:

1. **No PDF support.** `Scan.image` is a strict `ImageField`; a PDF
   upload (e.g. a scanned national ID or driver's license exported as a
   PDF) is rejected outright.
2. **Blocking OCR on the request thread.** OCR latency (model
   inference, multi-page documents) ties up a web worker for the
   duration of processing.

## Goal

Switch the pipeline to:

```
Upload (image or PDF)
  → Celery task (off the request thread either way)
    → PyMuPDF renders PDF pages to images if needed
    → OpenCV preprocesses (grayscale, deskew, adaptive threshold)
    → pytesseract extracts text
    → existing regex/keyword field-parsing logic (unchanged)
```

PaddleOCR is fully replaced by pytesseract. Processing moves off the
request thread into a Celery worker backed by Redis. The frontend
polls for the result instead of receiving it synchronously.

## Non-goals

- Real-time push (WebSocket/SSE) — polling the existing detail
  endpoint is sufficient.
- Keeping PaddleOCR as a fallback engine.
- OCR quality improvements beyond what OpenCV preprocessing +
  pytesseract already provide (no ML-based super-resolution, etc.).

## Architecture & data flow

```
POST /scans/ (image or PDF, multipart field "file")
  → ScanCreateSerializer validates content-type (jpeg/png/webp/pdf) and size (10MB cap)
  → Scan row created: status=PENDING, source_file=<raw upload>
  → process_scan.delay(scan.id) queued to Celery
  → 202 Accepted: serialized scan (status: "pending")

Celery worker (scans.tasks.process_scan):
  → read source_file
  → if PDF: scans.ocr.pdf.render_pdf_pages() renders each page to a PIL image (PyMuPDF, ~200 DPI)
    if image: load_and_normalize() (PIL, EXIF-transpose + RGB)
  → per page: scans.ocr.preprocess.preprocess_for_ocr() — grayscale → deskew → adaptive threshold (OpenCV)
  → per page: scans.ocr.engine.run_ocr() — pytesseract → line list {text, confidence, bbox}
  → multi-page: concatenate line lists in page order
  → scans.ocr.parsers.parse_fields(document_type, lines) — UNCHANGED, engine-agnostic
  → save first rendered page into Scan.image (viewable preview, any input type)
  → save Scan: status (SUCCESS/LOW_CONFIDENCE/FAILED), extracted_fields, raw_ocr_text,
    overall_confidence, processing_time_ms, error_message

Frontend: after upload, poll GET /scans/{id}/ every ~2s while status === "pending";
stop on success/low_confidence/failed.
```

The parser layer (`scans/ocr/parsers/*`) requires **no changes** — it
already consumes an engine-agnostic list of
`{"text": str, "confidence": float, "bbox": [[x,y],...]}` dicts sorted
top-to-bottom. Only the engine/preprocessing layer is replaced.

## Model changes

`scans/models.py` (new migration):

- `image` (`ImageField`, unchanged): always a viewable image — the
  first rendered page for PDFs, the (EXIF-corrected) upload itself for
  images. Populated by the Celery task, not at upload time.
- `source_file` (new `FileField`, `upload_to="scans/source/%Y/%m/%d/"`):
  the raw upload as given, image or PDF. Used as OCR input. A generic
  `FileField` (not `ImageField`) so PDFs pass Django's validation.
- `status` default remains `PENDING`; it is now a real, observable
  state returned to the client (previously transient/unobserved since
  processing was synchronous).

## Celery setup

- `config/celery.py`: standard Django+Celery app (`Celery("config")`,
  `config.from_object("django.conf:settings", namespace="CELERY")`,
  `autodiscover_tasks()`), imported from `config/__init__.py`.
- Settings: `CELERY_BROKER_URL` / `CELERY_RESULT_BACKEND` default to
  `redis://localhost:6379/0`, overridable via `.env`. Test settings set
  `CELERY_TASK_ALWAYS_EAGER=True` so tests run tasks synchronously
  without a broker.
- `scans/tasks.py`: `process_scan(scan_id)` as a `shared_task`,
  containing the pipeline logic currently inline in
  `ScanViewSet.create()`. Same error handling as today:
  `UnidentifiedImageError` / unreadable-PDF → `FAILED` with a clear
  `error_message`; any other exception → logged, `FAILED`,
  generic `error_message`. `processing_time_ms` measured within the
  task.

## PDF rendering — `scans/ocr/pdf.py` (new)

```python
def render_pdf_pages(file_bytes: bytes, dpi: int = 200) -> list[PIL.Image.Image]:
    ...
```

Uses PyMuPDF (`fitz.open(stream=file_bytes, filetype="pdf")`), renders
each page via `page.get_pixmap(dpi=dpi)`, converts to a PIL Image.
Raises `ValueError` on a corrupt/encrypted/unreadable PDF — caught by
`process_scan` the same way as `UnidentifiedImageError` is today.

Multi-page PDFs: **all pages are OCR'd**, and their line lists are
concatenated in page order before parsing (chosen over "first page
only" or "reject multi-page" so a single front+back PDF upload is
usable in one shot). This means a field keyword match on page 2 can
satisfy a field the parser didn't find on page 1 — acceptable since
`resolve_field` already takes the first match found on the (now
longer) combined line list.

## Preprocessing — `scans/ocr/preprocess.py` (rewritten)

- `load_and_normalize(file_obj)`: kept as-is for image uploads (PIL,
  EXIF-transpose, force RGB) — this still needs to happen before
  OpenCV touches the pixels.
- `preprocess_for_ocr(pil_image) -> np.ndarray` (new): convert to an
  OpenCV array, grayscale, deskew (estimate skew angle via
  `cv2.minAreaRect` on the thresholded text mask, rotate to correct),
  adaptive threshold (`cv2.adaptiveThreshold`) to binarize for
  tesseract. Applied per rendered page (image or PDF-derived).

## OCR engine — `scans/ocr/engine.py` (rewritten around pytesseract)

- No singleton/model-loading: pytesseract shells out to the `tesseract`
  binary per call — there is nothing to warm up. `warm_up()` and the
  corresponding call in `ScansConfig.ready()` (`apps.py`) are deleted.
- `run_ocr(preprocessed_image: np.ndarray) -> list[dict]`: calls
  `pytesseract.image_to_data(image, output_type=Output.DICT)`, groups
  word-level boxes into lines by `(block_num, par_num, line_num)`,
  joins words per line with spaces, averages word confidences per
  line, and computes a line bbox from its word boxes — producing the
  **exact same shape** `{"text", "confidence", "bbox": [[x,y],...]}`
  the parser layer already expects, sorted top-to-bottom by bbox
  y-coordinate (matching today's contract).
- Called once per page; `process_scan` concatenates the resulting line
  lists across pages in order before calling `parse_fields`.

## API contract changes

- `ScanCreateSerializer`: multipart field renamed from `image` to
  `file` (clearer now that it accepts images or PDFs); validates
  content-type is one of `image/jpeg`, `image/png`, `image/webp`,
  `application/pdf`; same 10MB cap.
- `ScanViewSet.create()`: shrinks to validate → create `Scan`
  (`source_file=..., document_type=..., status=PENDING`) →
  `process_scan.delay(scan.pk)` → return `202 Accepted` with the
  serialized (pending) scan. All OCR logic moves to `tasks.py`.
- `ScanDetailSerializer` / `ScanListSerializer`: field lists unchanged
  — `image` always resolves to a viewable preview regardless of
  original upload type.

## Frontend changes

- `DropzoneUploader.tsx`: add `"application/pdf"` to `ACCEPTED_TYPES`.
- `lib/api.ts`: `uploadScan` sends the multipart field as `file`
  instead of `image`.
- `hooks/useUploadScan.ts`: after a successful upload (`202`,
  `status: "pending"`), poll `getScan(id)` every ~2s until status is
  `success`, `low_confidence`, or `failed`, then surface the final
  `ScanDetail`. `pending` is already a valid `ScanStatus` in
  `lib/types.ts`, so `ExtractedFieldsCard` and the scan detail page can
  show a "Processing…" state for it with minimal changes.

## Dependencies & infra

`backend/requirements.txt`:
- Remove: `paddlepaddle`, `paddleocr`.
- Add: `celery>=5.4`, `redis>=5.0`, `pymupdf>=1.24`,
  `opencv-python-headless>=4.10`, `pytesseract>=0.3.13`, `numpy`
  (pinned explicitly since preprocessing uses it directly, not just as
  a transitive dep).

`backend/Dockerfile`:
- Replace PaddleOCR-specific apt packages with `tesseract-ocr` (the
  actual OCR engine binary pytesseract shells out to — not a Python
  wheel). Keep only the OpenCV-headless system libs actually required
  (verify empirically at implementation time; likely
  `libglib2.0-0 libsm6 libxext6`).
- Add a worker entrypoint/command variant:
  `celery -A config worker -l info`.

`docker-compose.yml`:
- Add a `redis` service (`image: redis:7-alpine`).
- Add a `worker` service: same build context as `backend`, command
  `celery -A config worker -l info`, same env/volumes (`media/` volume
  for file access, DB access to update `Scan` rows).
- Remove the `paddleocr_models` volume.
- Both `backend` and `worker` get
  `CELERY_BROKER_URL=redis://redis:6379/0`.

`backend/.env.example`: add
`CELERY_BROKER_URL=redis://localhost:6379/0` for local (non-Docker)
dev — a local Redis instance is already available in this environment.

## Testing

- `scans/tests/test_parsers.py`: unchanged — tests the parser layer
  directly against hand-built line lists, already engine-agnostic.
- New `test_pdf.py`: render a small generated single/multi-page PDF
  fixture via PyMuPDF, verify page count and image output.
- New `test_engine.py`: run pytesseract against a small rendered
  fixture image with known text, verify line-grouping produces the
  expected shape and roughly correct text.
- New `test_tasks.py`: run `process_scan` with
  `CELERY_TASK_ALWAYS_EAGER=True` (no real broker needed), asserting
  status transitions for a valid image, a valid multi-page PDF, a
  corrupt PDF, and an unreadable image.
- `test_views.py` (extend): assert `202` + `status: "pending"` on
  `create()`, and that `process_scan.delay` is called (mocked) rather
  than executing inline.

## Error handling (unchanged behavior, moved location)

Same failure modes as today, now surfacing via the polled `status`
field instead of the synchronous response:
- Unreadable/corrupt image → `FAILED`, "Uploaded file is not a
  readable image."
- Corrupt/encrypted/unreadable PDF → `FAILED`, an equivalent clear
  message from `render_pdf_pages`.
- Any other unexpected exception → logged with traceback, `FAILED`,
  generic "OCR processing failed unexpectedly." message.
- Low overall field-confidence (below `LOW_CONFIDENCE_THRESHOLD =
  0.6`) → `LOW_CONFIDENCE`, same threshold logic as today.
