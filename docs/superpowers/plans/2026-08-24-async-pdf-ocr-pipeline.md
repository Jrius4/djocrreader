# Async PDF/Image OCR Pipeline Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the synchronous, PaddleOCR-based, image-only scan pipeline with an async Celery pipeline that accepts images or PDFs, renders PDF pages with PyMuPDF, preprocesses with OpenCV, and extracts text with pytesseract — while keeping the existing regex/keyword field-parsing layer untouched.

**Architecture:** `POST /scans/` validates and stores the upload, creates a `Scan` row (`status=pending`), queues `scans.tasks.process_scan` on Celery, and returns `202` immediately. The worker renders page(s) (PyMuPDF for PDFs, PIL passthrough for images), preprocesses each page with OpenCV (grayscale → deskew → adaptive threshold), runs pytesseract per page, concatenates line lists across pages, and hands them to the existing engine-agnostic parser layer. The frontend polls `GET /scans/{id}/` until the status leaves `pending`.

**Tech Stack:** Django 6.1, Django REST Framework, Celery 5.x + Redis broker/backend, PyMuPDF (`pymupdf`), OpenCV (`opencv-python-headless`), pytesseract (wraps the `tesseract-ocr` system binary), Next.js 16 frontend.

**Spec:** `docs/superpowers/specs/2026-08-24-async-pdf-ocr-pipeline-design.md`

## Global Constraints

- Confidence values everywhere in the OCR pipeline stay on a **0.0–1.0 scale** (pytesseract's raw `conf` is 0–100 — divide by 100 when building line dicts) — `LOW_CONFIDENCE_THRESHOLD = 0.6` and the parser layer both assume this scale.
- Pin `opencv-python-headless==4.11.0.86` exactly. The unpinned latest (`5.0.0.93`) is **broken in this environment** — `cv2` imports as an empty namespace package (`cv2.__file__` is `None`, no attributes like `cv2.rectangle` exist). Verified live in the project venv during planning.
- Detect PDF vs. image uploads by **magic bytes** (`file_bytes[:5] == b"%PDF-"`), not filename/extension — robust regardless of what name the client sent.
- The parser layer (`scans/ocr/parsers/*`) is **not modified** in this plan — it already consumes `{"text": str, "confidence": float, "bbox": [[x,y],...]}` line dicts sorted top-to-bottom; the new engine must produce exactly that shape.
- Celery tasks are tested by calling the task function **directly** (e.g. `process_scan(scan.id)`), not via `.delay()` — this runs synchronously in-process with no broker required for tests, and avoids Celery eager-mode configuration entirely.
- The `tesseract-ocr` system binary is **not installed** in this environment and the agent has no passwordless sudo. Task 1 includes a step the human must run themselves. Tasks 4 and 7's tests cannot pass until that step is done.
- All backend commands below assume `cd backend` first and use the project's existing venv at `backend/venv/bin/`.
- The frontend has no test framework installed (no jest/vitest/testing-library) — frontend tasks are verified via TypeScript type-checking (`npx tsc --noEmit`) and a documented manual browser check, not automated tests. Do not introduce a new test framework; that's out of scope.

---

### Task 1: Dependencies — remove PaddleOCR, add the new pipeline libraries

**Files:**
- Modify: `backend/requirements.txt`

**Interfaces:**
- Produces: `celery`, `redis`, `pymupdf`, `opencv-python-headless`, `pytesseract`, `numpy` importable in `backend/venv`.

- [ ] **Step 1 (USER ACTION REQUIRED — the agent cannot run this): install the tesseract OCR binary**

pytesseract is only a wrapper around the `tesseract` CLI binary — it does not ship the OCR engine itself. Ask the user to run, in their own terminal (or via `!` in this session):

```bash
sudo apt-get update && sudo apt-get install -y tesseract-ocr
```

Confirm it's on PATH before continuing:

```bash
tesseract --version
```

Expected: prints a version string (e.g. `tesseract 5.x.x`). Do not proceed to Task 4/7 testing until this succeeds.

- [ ] **Step 2: Update `backend/requirements.txt`**

Remove the PaddleOCR lines, add the new pipeline dependencies:

```
Django>=5.0
djangorestframework>=3.15
django-cors-headers>=4.4
Pillow>=10.4
python-dotenv>=1.0
setuptools
celery>=5.4
redis>=5.0
pymupdf>=1.24
opencv-python-headless==4.11.0.86
pytesseract>=0.3.13
numpy>=1.26
```

- [ ] **Step 3: Install into the project venv**

```bash
cd backend
venv/bin/pip uninstall -y paddleocr paddlepaddle opencv-python opencv-contrib-python
venv/bin/pip install -r requirements.txt
```

- [ ] **Step 4: Verify all imports resolve correctly, including the cv2 pin**

```bash
cd backend
venv/bin/python3 -c "
import cv2, numpy as np, pymupdf, pytesseract, celery, redis
img = np.zeros((10, 10), dtype=np.uint8)
cv2.rectangle(img, (1, 1), (5, 5), 255, -1)
print('all imports OK, cv2 functional')
"
```

Expected: `all imports OK, cv2 functional`. If this raises `AttributeError: module 'cv2' has no attribute 'rectangle'`, the pin didn't take — re-run Step 3.

- [ ] **Step 5: Commit**

```bash
git add backend/requirements.txt
git commit -m "chore: replace PaddleOCR deps with pytesseract/OpenCV/PyMuPDF pipeline deps"
```

---

### Task 2: PDF page rendering (`scans/ocr/pdf.py`)

**Files:**
- Create: `backend/scans/ocr/pdf.py`
- Create: `backend/scans/tests/fixtures/pdf_fixtures.py`
- Test: `backend/scans/tests/test_pdf.py`

**Interfaces:**
- Produces: `render_pdf_pages(file_bytes: bytes, dpi: int = 200) -> list[PIL.Image.Image]` — raises `PdfRenderError` (importable from `scans.ocr.pdf`) on a corrupt, encrypted, or empty PDF.
- Produces (test fixture, reused by Task 7): `build_pdf_bytes(pages_of_lines: list[list[str]], page_size=(400,200)) -> bytes` and `build_encrypted_pdf_bytes() -> bytes` in `scans/tests/fixtures/pdf_fixtures.py`.

- [ ] **Step 1: Write the fixture helpers**

`backend/scans/tests/fixtures/pdf_fixtures.py`:

```python
import pymupdf


def build_pdf_bytes(pages_of_lines, page_size=(400, 200)):
    """Build in-memory PDF bytes; each element of `pages_of_lines` is a list
    of text lines rendered onto its own page."""
    document = pymupdf.open()
    for lines in pages_of_lines:
        page = document.new_page(width=page_size[0], height=page_size[1])
        y = 40
        for line in lines:
            page.insert_text((20, y), line, fontsize=18)
            y += 30
    pdf_bytes = document.tobytes()
    document.close()
    return pdf_bytes


def build_encrypted_pdf_bytes():
    document = pymupdf.open()
    page = document.new_page(width=200, height=100)
    page.insert_text((20, 40), "secret")
    pdf_bytes = document.tobytes(
        encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="owner", user_pw="user"
    )
    document.close()
    return pdf_bytes
```

- [ ] **Step 2: Write the failing tests**

`backend/scans/tests/test_pdf.py`:

```python
from django.test import SimpleTestCase

from scans.ocr.pdf import PdfRenderError, render_pdf_pages

from .fixtures.pdf_fixtures import build_encrypted_pdf_bytes, build_pdf_bytes


class RenderPdfPagesTests(SimpleTestCase):
    def test_renders_single_page_to_one_image(self):
        pdf_bytes = build_pdf_bytes([["HELLO WORLD"]])

        pages = render_pdf_pages(pdf_bytes)

        self.assertEqual(len(pages), 1)
        self.assertEqual(pages[0].mode, "RGB")

    def test_renders_multi_page_pdf_in_order(self):
        pdf_bytes = build_pdf_bytes([["PAGE ONE"], ["PAGE TWO"], ["PAGE THREE"]])

        pages = render_pdf_pages(pdf_bytes)

        self.assertEqual(len(pages), 3)

    def test_corrupt_pdf_raises_pdf_render_error(self):
        with self.assertRaises(PdfRenderError):
            render_pdf_pages(b"not a pdf at all")

    def test_encrypted_pdf_raises_pdf_render_error(self):
        pdf_bytes = build_encrypted_pdf_bytes()

        with self.assertRaises(PdfRenderError):
            render_pdf_pages(pdf_bytes)
```

- [ ] **Step 3: Run tests to verify they fail**

```bash
cd backend
venv/bin/python manage.py test scans.tests.test_pdf -v 2
```

Expected: FAIL / ERROR — `scans.ocr.pdf` module does not exist yet.

- [ ] **Step 4: Implement `backend/scans/ocr/pdf.py`**

```python
import pymupdf
from PIL import Image


class PdfRenderError(ValueError):
    """Raised when a PDF cannot be opened or rendered."""


def render_pdf_pages(file_bytes, dpi=200):
    """Render every page of a PDF to a list of RGB PIL Images.

    Raises PdfRenderError if the PDF is corrupt, encrypted, or has no pages.
    """
    try:
        document = pymupdf.open(stream=file_bytes, filetype="pdf")
    except Exception as exc:
        raise PdfRenderError("Uploaded file is not a readable PDF.") from exc

    if document.is_encrypted:
        document.close()
        raise PdfRenderError("Uploaded PDF is password-protected.")

    if document.page_count == 0:
        document.close()
        raise PdfRenderError("Uploaded PDF has no pages.")

    pages = []
    try:
        for page in document:
            pixmap = page.get_pixmap(dpi=dpi)
            mode = "RGB" if pixmap.alpha == 0 else "RGBA"
            image = Image.frombytes(mode, (pixmap.width, pixmap.height), pixmap.samples)
            if image.mode != "RGB":
                image = image.convert("RGB")
            pages.append(image)
    finally:
        document.close()

    return pages
```

- [ ] **Step 5: Run tests to verify they pass**

```bash
cd backend
venv/bin/python manage.py test scans.tests.test_pdf -v 2
```

Expected: `OK` (4 tests).

- [ ] **Step 6: Commit**

```bash
git add backend/scans/ocr/pdf.py backend/scans/tests/fixtures/pdf_fixtures.py backend/scans/tests/test_pdf.py
git commit -m "feat: render PDF pages to images via PyMuPDF"
```

---

### Task 3: OpenCV preprocessing (`scans/ocr/preprocess.py`)

**Files:**
- Modify: `backend/scans/ocr/preprocess.py`
- Test: `backend/scans/tests/test_preprocess.py`

**Interfaces:**
- Consumes: nothing from earlier tasks.
- Produces: `load_and_normalize(file_obj) -> PIL.Image.Image` (unchanged signature, kept for image uploads), `preprocess_for_ocr(pil_image: PIL.Image.Image) -> numpy.ndarray` (new — 2D `uint8` array, deskewed and binarized, values in `{0, 255}`). Consumed by Task 4's `run_ocr` and Task 6's `process_scan`.

- [ ] **Step 1: Write the failing tests**

`backend/scans/tests/test_preprocess.py`:

```python
import numpy as np
from django.test import SimpleTestCase
from PIL import Image, ImageDraw

from scans.ocr.preprocess import preprocess_for_ocr


def _build_test_image():
    image = Image.new("RGB", (400, 200), color="white")
    draw = ImageDraw.Draw(image)
    for y in range(40, 160, 30):
        draw.rectangle([50, y, 350, y + 15], fill="black")
    return image


class PreprocessForOcrTests(SimpleTestCase):
    def test_returns_binary_grayscale_array_same_size_as_input(self):
        image = _build_test_image()

        result = preprocess_for_ocr(image)

        self.assertEqual(result.ndim, 2)
        self.assertEqual(result.shape, (200, 400))
        self.assertEqual(result.dtype, np.uint8)
        self.assertTrue(set(np.unique(result).tolist()).issubset({0, 255}))

    def test_handles_non_rgb_input_without_error(self):
        image = _build_test_image().convert("L")

        result = preprocess_for_ocr(image)

        self.assertEqual(result.ndim, 2)
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
cd backend
venv/bin/python manage.py test scans.tests.test_preprocess -v 2
```

Expected: FAIL — `preprocess_for_ocr` does not exist yet.

- [ ] **Step 3: Rewrite `backend/scans/ocr/preprocess.py`**

```python
import cv2
import numpy as np
from PIL import Image, ImageOps


def load_and_normalize(file_obj):
    """Load an uploaded image file, fix EXIF rotation, and force RGB.

    Phone-camera photos frequently carry an EXIF orientation tag that OCR
    engines don't read, so this must happen before the image is preprocessed.
    """
    image = Image.open(file_obj)
    image = ImageOps.exif_transpose(image)
    if image.mode != "RGB":
        image = image.convert("RGB")
    return image


def _deskew(gray):
    """Estimate and correct small rotation using the text pixel mass."""
    inverted = cv2.bitwise_not(gray)
    _, binary = cv2.threshold(inverted, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    coordinates = cv2.findNonZero(binary)
    if coordinates is None:
        return gray

    angle = cv2.minAreaRect(coordinates)[-1]
    if angle < -45:
        angle = -(90 + angle)
    else:
        angle = -angle

    if abs(angle) < 0.1:
        return gray

    height, width = gray.shape
    center = (width // 2, height // 2)
    rotation_matrix = cv2.getRotationMatrix2D(center, angle, 1.0)
    return cv2.warpAffine(
        gray,
        rotation_matrix,
        (width, height),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_REPLICATE,
    )


def preprocess_for_ocr(pil_image):
    """Convert a PIL image into a deskewed, binarized array ready for OCR."""
    rgb_array = np.array(pil_image.convert("RGB"))
    bgr_array = cv2.cvtColor(rgb_array, cv2.COLOR_RGB2BGR)
    gray = cv2.cvtColor(bgr_array, cv2.COLOR_BGR2GRAY)
    deskewed = _deskew(gray)
    return cv2.adaptiveThreshold(
        deskewed,
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY,
        31,
        15,
    )
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
cd backend
venv/bin/python manage.py test scans.tests.test_preprocess -v 2
```

Expected: `OK` (2 tests).

- [ ] **Step 5: Commit**

```bash
git add backend/scans/ocr/preprocess.py backend/scans/tests/test_preprocess.py
git commit -m "feat: rewrite preprocessing around OpenCV (deskew + adaptive threshold)"
```

---

### Task 4: pytesseract OCR engine (`scans/ocr/engine.py`)

**Files:**
- Modify: `backend/scans/ocr/engine.py`
- Modify: `backend/scans/apps.py`
- Create: `backend/scans/tests/fixtures/text_image.py`
- Test: `backend/scans/tests/test_engine.py`

**Requires:** `tesseract-ocr` installed (Task 1, Step 1). Skip running this task's tests until that's confirmed.

**Interfaces:**
- Consumes: `scans.ocr.preprocess.preprocess_for_ocr` (Task 3) in tests only — `run_ocr` itself just needs any array/image pytesseract accepts.
- Produces: `run_ocr(preprocessed_image) -> list[dict]` where each dict is `{"text": str, "confidence": float (0.0-1.0), "bbox": [[x,y],[x,y],[x,y],[x,y]]}`, sorted top-to-bottom. This is the exact contract `scans/ocr/parsers/*` already expects — **do not change that shape**.
- Produces (test fixture, reused by Task 6): `render_text_image(lines, width=500, height=250, dpi=200, fontsize=20) -> PIL.Image.Image` and `render_text_image_bytes(lines, **kwargs) -> bytes` in `scans/tests/fixtures/text_image.py`.

- [ ] **Step 1: Write the fixture helper**

`backend/scans/tests/fixtures/text_image.py`:

```python
import io

import pymupdf
from PIL import Image


def render_text_image(lines, width=500, height=250, dpi=200, fontsize=20):
    document = pymupdf.open()
    page = document.new_page(width=width, height=height)
    y = 40
    for line in lines:
        page.insert_text((20, y), line, fontsize=fontsize)
        y += fontsize + 15
    pixmap = page.get_pixmap(dpi=dpi)
    image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
    document.close()
    return image


def render_text_image_bytes(lines, **kwargs):
    image = render_text_image(lines, **kwargs)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()
```

- [ ] **Step 2: Write the failing tests**

`backend/scans/tests/test_engine.py`:

```python
from django.test import SimpleTestCase

from scans.ocr.engine import run_ocr
from scans.ocr.preprocess import preprocess_for_ocr

from .fixtures.text_image import render_text_image


class RunOcrTests(SimpleTestCase):
    def test_extracts_lines_top_to_bottom_with_expected_shape(self):
        image = render_text_image(["HELLO WORLD", "SECOND LINE"])
        preprocessed = preprocess_for_ocr(image)

        lines = run_ocr(preprocessed)

        self.assertGreaterEqual(len(lines), 2)
        for line in lines:
            self.assertIn("text", line)
            self.assertIn("confidence", line)
            self.assertIn("bbox", line)
            self.assertEqual(len(line["bbox"]), 4)
            self.assertTrue(0.0 <= line["confidence"] <= 1.0)

        combined_text = " ".join(line["text"] for line in lines).upper()
        self.assertIn("HELLO", combined_text)
        self.assertIn("SECOND", combined_text)

        first_y = sum(point[1] for point in lines[0]["bbox"]) / 4
        last_y = sum(point[1] for point in lines[-1]["bbox"]) / 4
        self.assertLessEqual(first_y, last_y)
```

- [ ] **Step 3: Run tests to verify they fail**

```bash
cd backend
venv/bin/python manage.py test scans.tests.test_engine -v 2
```

Expected: FAIL — current `run_ocr` expects a PaddleOCR-shaped call and there's no `_get_ocr` compatible with this input.

- [ ] **Step 4: Rewrite `backend/scans/ocr/engine.py`**

```python
"""Thin adapter around pytesseract producing the line-list shape the
engine-agnostic parser layer (scans/ocr/parsers/*) expects.
"""
import pytesseract
from pytesseract import Output


def run_ocr(preprocessed_image):
    """Run pytesseract on a preprocessed (grayscale/binarized) array.

    Returns: [{"text": str, "confidence": float, "bbox": [[x, y], ...]}, ...]
    sorted top-to-bottom, confidence on a 0.0-1.0 scale.
    """
    data = pytesseract.image_to_data(preprocessed_image, output_type=Output.DICT)

    grouped = {}
    order = []
    for index, text in enumerate(data["text"]):
        text = text.strip()
        if not text:
            continue
        key = (data["block_num"][index], data["par_num"][index], data["line_num"][index])
        if key not in grouped:
            grouped[key] = {"words": [], "confidences": [], "boxes": []}
            order.append(key)
        entry = grouped[key]
        entry["words"].append(text)
        confidence = float(data["conf"][index])
        if confidence >= 0:
            entry["confidences"].append(confidence)
        left, top = data["left"][index], data["top"][index]
        width, height = data["width"][index], data["height"][index]
        entry["boxes"].append((left, top, left + width, top + height))

    lines = []
    for key in order:
        entry = grouped[key]
        xs = [box[0] for box in entry["boxes"]] + [box[2] for box in entry["boxes"]]
        ys = [box[1] for box in entry["boxes"]] + [box[3] for box in entry["boxes"]]
        x_min, x_max = min(xs), max(xs)
        y_min, y_max = min(ys), max(ys)
        confidence = (
            sum(entry["confidences"]) / len(entry["confidences"]) / 100.0
            if entry["confidences"]
            else 0.0
        )
        lines.append(
            {
                "text": " ".join(entry["words"]),
                "confidence": confidence,
                "bbox": [[x_min, y_min], [x_max, y_min], [x_max, y_max], [x_min, y_max]],
            }
        )

    lines.sort(key=lambda line: sum(point[1] for point in line["bbox"]) / len(line["bbox"]))
    return lines
```

- [ ] **Step 5: Remove the PaddleOCR warm-up hook from `backend/scans/apps.py`**

Replace the entire file with:

```python
from django.apps import AppConfig


class ScansConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "scans"
```

pytesseract shells out to the `tesseract` binary per call — there is no model to warm up, so `ready()` and the `warm_up()`/`RUN_MAIN` dance are no longer needed.

- [ ] **Step 6: Run tests to verify they pass, and confirm the app still boots**

```bash
cd backend
venv/bin/python manage.py check
venv/bin/python manage.py test scans.tests.test_engine -v 2
```

Expected: `check` reports no issues; test run is `OK` (1 test).

- [ ] **Step 7: Commit**

```bash
git add backend/scans/ocr/engine.py backend/scans/apps.py backend/scans/tests/fixtures/text_image.py backend/scans/tests/test_engine.py
git commit -m "feat: replace PaddleOCR engine with pytesseract"
```

---

### Task 5: Model changes — `source_file` field, `image` becomes optional

**Files:**
- Modify: `backend/scans/models.py`
- Create: `backend/scans/migrations/0002_scan_source_file.py`
- Test: `backend/scans/tests/test_models.py`

**Interfaces:**
- Produces: `Scan.source_file` (`FileField`, required at creation — the raw upload, image or PDF). `Scan.image` (`ImageField`, now `blank=True` — populated later by the Celery task as a viewable preview). Consumed by Task 6 (Celery wiring doesn't touch this) and Task 7 (`process_scan` reads `source_file`, writes `image`) and Task 8 (`views.py`/`serializers.py`).

- [ ] **Step 1: Write the failing test**

`backend/scans/tests/test_models.py`:

```python
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from scans.models import Scan


class ScanModelTests(TestCase):
    def test_can_create_scan_with_only_source_file(self):
        upload = SimpleUploadedFile("id.jpg", b"fake-image-bytes", content_type="image/jpeg")

        scan = Scan.objects.create(source_file=upload, document_type=Scan.DocumentType.NATIONAL_ID)

        self.assertEqual(scan.status, Scan.Status.PENDING)
        self.assertFalse(scan.image)
        self.assertTrue(scan.source_file.name.endswith("id.jpg"))
```

- [ ] **Step 2: Run test to verify it fails**

```bash
cd backend
venv/bin/python manage.py test scans.tests.test_models -v 2
```

Expected: FAIL with `TypeError: 'source_file' is an invalid keyword argument for this function` (field doesn't exist yet).

- [ ] **Step 3: Update `backend/scans/models.py`**

Change line 16 and add a new field right after it:

```python
    image = models.ImageField(upload_to="scans/%Y/%m/%d/", blank=True)
    source_file = models.FileField(upload_to="scans/source/%Y/%m/%d/")
```

- [ ] **Step 4: Generate and write the migration**

`backend/scans/migrations/0002_scan_source_file.py`:

```python
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('scans', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='scan',
            name='source_file',
            field=models.FileField(default='', upload_to='scans/source/%Y/%m/%d/'),
            preserve_default=False,
        ),
        migrations.AlterField(
            model_name='scan',
            name='image',
            field=models.ImageField(blank=True, upload_to='scans/%Y/%m/%d/'),
        ),
    ]
```

- [ ] **Step 5: Apply the migration and run the test**

```bash
cd backend
venv/bin/python manage.py migrate
venv/bin/python manage.py test scans.tests.test_models -v 2
```

Expected: `OK` (1 test).

- [ ] **Step 6: Commit**

```bash
git add backend/scans/models.py backend/scans/migrations/0002_scan_source_file.py backend/scans/tests/test_models.py
git commit -m "feat: add Scan.source_file, make Scan.image optional"
```

---

### Task 6: Celery app wiring

**Files:**
- Create: `backend/config/celery.py`
- Modify: `backend/config/__init__.py`
- Modify: `backend/config/settings.py`
- Modify: `backend/.env.example`

**Interfaces:**
- Produces: `config.celery.app` (a configured `Celery` instance, importable as `celery_app` from `config`). `settings.CELERY_BROKER_URL` / `settings.CELERY_RESULT_BACKEND`. Consumed by Task 7's `@shared_task`.

There's no application logic to unit-test here — this is infra wiring, verified by a concrete shell command per the Global Constraints note on setup steps.

- [ ] **Step 1: Create `backend/config/celery.py`**

```python
import os

from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

app = Celery("config")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()
```

- [ ] **Step 2: Update `backend/config/__init__.py`**

```python
from .celery import app as celery_app

__all__ = ("celery_app",)
```

- [ ] **Step 3: Add Celery settings to `backend/config/settings.py`**

Add near the bottom, after the `REST_FRAMEWORK` block:

```python
CELERY_BROKER_URL = os.environ.get("CELERY_BROKER_URL", "redis://localhost:6379/0")
CELERY_RESULT_BACKEND = os.environ.get("CELERY_RESULT_BACKEND", CELERY_BROKER_URL)
```

- [ ] **Step 4: Add the broker URL to `backend/.env.example`**

Append:

```
CELERY_BROKER_URL=redis://localhost:6379/0
```

- [ ] **Step 5: Verify the Celery app loads and picks up the setting**

```bash
cd backend
venv/bin/python manage.py shell -c "from config.celery import app; print(app.conf.broker_url)"
```

Expected: `redis://localhost:6379/0`.

- [ ] **Step 6: Commit**

```bash
git add backend/config/celery.py backend/config/__init__.py backend/config/settings.py backend/.env.example
git commit -m "feat: wire up Celery app with Redis broker/result backend"
```

---

### Task 7: Celery task — `process_scan`

**Files:**
- Create: `backend/scans/tasks.py`
- Test: `backend/scans/tests/test_tasks.py`

**Requires:** `tesseract-ocr` installed (Task 1, Step 1); Tasks 2, 3, 4, 5, 6 complete.

**Interfaces:**
- Consumes: `scans.ocr.pdf.render_pdf_pages` / `PdfRenderError` (Task 2), `scans.ocr.preprocess.load_and_normalize` / `preprocess_for_ocr` (Task 3), `scans.ocr.engine.run_ocr` (Task 4), `scans.ocr.parsers.parse_fields` (unchanged), `Scan.source_file` / `Scan.image` (Task 5).
- Produces: `process_scan(scan_id: int)` — a `@shared_task`. Callable directly in tests (no broker needed) or via `.delay(scan_id)` in production. Consumed by Task 8's `views.py`.

- [ ] **Step 1: Write the failing tests**

`backend/scans/tests/test_tasks.py`:

```python
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from scans.models import Scan
from scans.tasks import process_scan

from .fixtures.pdf_fixtures import build_pdf_bytes
from .fixtures.text_image import render_text_image_bytes


class ProcessScanTaskTests(TestCase):
    def _create_scan(self, file_bytes, filename, content_type, document_type=Scan.DocumentType.NATIONAL_ID):
        upload = SimpleUploadedFile(filename, file_bytes, content_type=content_type)
        return Scan.objects.create(source_file=upload, document_type=document_type)

    def test_successful_image_scan_extracts_fields_and_saves_preview(self):
        image_bytes = render_text_image_bytes(["NAME: JANE MUKASA", "SEX: F"])
        scan = self._create_scan(image_bytes, "id.png", "image/png")

        process_scan(scan.id)
        scan.refresh_from_db()

        self.assertIn(scan.status, {Scan.Status.SUCCESS, Scan.Status.LOW_CONFIDENCE})
        self.assertTrue(scan.image)
        self.assertIn("JANE MUKASA", scan.raw_ocr_text)
        self.assertIsNotNone(scan.processing_time_ms)

    def test_multi_page_pdf_merges_lines_from_all_pages(self):
        pdf_bytes = build_pdf_bytes([["NAME: JOHN DOE"], ["LICENSE NO: DL987654321"]])
        scan = self._create_scan(
            pdf_bytes, "license.pdf", "application/pdf", document_type=Scan.DocumentType.DRIVERS_LICENSE
        )

        process_scan(scan.id)
        scan.refresh_from_db()

        self.assertIn("JOHN DOE", scan.raw_ocr_text)
        self.assertIn("DL987654321", scan.raw_ocr_text)

    def test_corrupt_pdf_marks_scan_failed(self):
        scan = self._create_scan(b"%PDF-1.4\ncorrupted garbage, not a real pdf", "bad.pdf", "application/pdf")

        process_scan(scan.id)
        scan.refresh_from_db()

        self.assertEqual(scan.status, Scan.Status.FAILED)
        self.assertTrue(scan.error_message)

    def test_unreadable_image_marks_scan_failed(self):
        scan = self._create_scan(b"not an image", "photo.jpg", "image/jpeg")

        process_scan(scan.id)
        scan.refresh_from_db()

        self.assertEqual(scan.status, Scan.Status.FAILED)
        self.assertEqual(scan.error_message, "Uploaded file is not a readable image.")
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
cd backend
venv/bin/python manage.py test scans.tests.test_tasks -v 2
```

Expected: FAIL — `scans.tasks` module does not exist yet.

- [ ] **Step 3: Implement `backend/scans/tasks.py`**

```python
import io
import logging
import time

from celery import shared_task
from django.core.files.base import ContentFile
from PIL import UnidentifiedImageError

from .models import Scan
from .ocr.engine import run_ocr
from .ocr.parsers import parse_fields
from .ocr.pdf import PdfRenderError, render_pdf_pages
from .ocr.preprocess import load_and_normalize, preprocess_for_ocr

logger = logging.getLogger(__name__)

LOW_CONFIDENCE_THRESHOLD = 0.6
PDF_MAGIC_BYTES = b"%PDF-"


def _render_pages(file_bytes):
    """Return a list of RGB PIL images to OCR for this upload."""
    if file_bytes[:5] == PDF_MAGIC_BYTES:
        return render_pdf_pages(file_bytes)
    return [load_and_normalize(io.BytesIO(file_bytes))]


@shared_task
def process_scan(scan_id):
    scan = Scan.objects.get(pk=scan_id)
    started_at = time.monotonic()

    try:
        scan.source_file.seek(0)
        file_bytes = scan.source_file.read()
        pages = _render_pages(file_bytes)

        lines = []
        for page in pages:
            preprocessed = preprocess_for_ocr(page)
            lines.extend(run_ocr(preprocessed))

        fields = parse_fields(scan.document_type, lines)

        found_confidences = [f["confidence"] for f in fields.values() if f["value"]]
        overall_confidence = (
            sum(found_confidences) / len(found_confidences) if found_confidences else 0.0
        )

        preview_buffer = io.BytesIO()
        pages[0].save(preview_buffer, format="PNG")
        scan.image.save(
            f"scan_{scan.pk}_preview.png",
            ContentFile(preview_buffer.getvalue()),
            save=False,
        )

        scan.extracted_fields = fields
        scan.raw_ocr_text = "\n".join(line["text"] for line in lines)
        scan.overall_confidence = overall_confidence
        scan.status = (
            Scan.Status.SUCCESS
            if overall_confidence >= LOW_CONFIDENCE_THRESHOLD and found_confidences
            else Scan.Status.LOW_CONFIDENCE
        )
    except UnidentifiedImageError:
        scan.status = Scan.Status.FAILED
        scan.error_message = "Uploaded file is not a readable image."
    except PdfRenderError as exc:
        scan.status = Scan.Status.FAILED
        scan.error_message = str(exc)
    except Exception:
        logger.exception("OCR processing failed for scan %s", scan.pk)
        scan.status = Scan.Status.FAILED
        scan.error_message = "OCR processing failed unexpectedly."
    finally:
        scan.processing_time_ms = int((time.monotonic() - started_at) * 1000)
        scan.save()
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
cd backend
venv/bin/python manage.py test scans.tests.test_tasks -v 2
```

Expected: `OK` (4 tests).

- [ ] **Step 5: Commit**

```bash
git add backend/scans/tasks.py backend/scans/tests/test_tasks.py
git commit -m "feat: add process_scan Celery task implementing the full OCR pipeline"
```

---

### Task 8: API contract — serializer and view changes

**Files:**
- Modify: `backend/scans/serializers.py`
- Modify: `backend/scans/views.py`
- Test: `backend/scans/tests/test_views.py`

**Interfaces:**
- Consumes: `scans.tasks.process_scan` (Task 7), `Scan.source_file` (Task 5).
- Produces: `POST /api/scans/` now returns `202 Accepted` with `status: "pending"` instead of `201` with final results. Multipart field renamed from `image` to `file`. Consumed by Task 10's frontend `uploadScan`.

- [ ] **Step 1: Write the failing tests**

`backend/scans/tests/test_views.py`:

```python
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from scans.models import Scan


class ScanCreateViewTests(TestCase):
    def setUp(self):
        self.client = APIClient()

    def _build_upload(self, content_type="image/png", filename="id.png"):
        return SimpleUploadedFile(filename, b"fake-bytes", content_type=content_type)

    @patch("scans.views.process_scan.delay")
    def test_create_returns_202_pending_and_queues_task(self, mock_delay):
        upload = self._build_upload()

        response = self.client.post(
            "/api/scans/",
            {"file": upload, "document_type": "national_id"},
            format="multipart",
        )

        self.assertEqual(response.status_code, status.HTTP_202_ACCEPTED)
        self.assertEqual(response.data["status"], "pending")
        scan = Scan.objects.get(pk=response.data["id"])
        mock_delay.assert_called_once_with(scan.pk)

    @patch("scans.views.process_scan.delay")
    def test_rejects_unsupported_content_type(self, mock_delay):
        upload = self._build_upload(content_type="text/plain", filename="notes.txt")

        response = self.client.post(
            "/api/scans/",
            {"file": upload, "document_type": "national_id"},
            format="multipart",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        mock_delay.assert_not_called()
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
cd backend
venv/bin/python manage.py test scans.tests.test_views -v 2
```

Expected: FAIL — current view still returns `201` synchronously and expects an `image` field.

- [ ] **Step 3: Update `backend/scans/serializers.py`**

```python
from rest_framework import serializers

from .models import Scan

MAX_UPLOAD_SIZE_BYTES = 10 * 1024 * 1024  # 10 MB
ACCEPTED_CONTENT_TYPES = {"image/jpeg", "image/png", "image/webp", "application/pdf"}


class ScanCreateSerializer(serializers.ModelSerializer):
    document_type = serializers.ChoiceField(
        choices=[Scan.DocumentType.NATIONAL_ID, Scan.DocumentType.DRIVERS_LICENSE]
    )
    file = serializers.FileField(source="source_file", write_only=True)

    class Meta:
        model = Scan
        fields = ["id", "file", "document_type"]
        read_only_fields = ["id"]

    def validate_file(self, file):
        if file.size > MAX_UPLOAD_SIZE_BYTES:
            raise serializers.ValidationError(
                f"File must be smaller than {MAX_UPLOAD_SIZE_BYTES // (1024 * 1024)}MB."
            )
        if file.content_type not in ACCEPTED_CONTENT_TYPES:
            raise serializers.ValidationError("File must be a JPEG, PNG, WEBP image or a PDF.")
        return file


class ScanDetailSerializer(serializers.ModelSerializer):
    class Meta:
        model = Scan
        fields = [
            "id",
            "document_type",
            "status",
            "image",
            "extracted_fields",
            "raw_ocr_text",
            "overall_confidence",
            "error_message",
            "processing_time_ms",
            "created_at",
        ]


class ScanListSerializer(serializers.ModelSerializer):
    class Meta:
        model = Scan
        fields = [
            "id",
            "document_type",
            "status",
            "image",
            "overall_confidence",
            "created_at",
        ]
```

- [ ] **Step 4: Update `backend/scans/views.py`**

```python
import logging

from rest_framework import status, viewsets
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response

from .models import Scan
from .serializers import ScanCreateSerializer, ScanDetailSerializer, ScanListSerializer
from .tasks import process_scan

logger = logging.getLogger(__name__)


class ScanViewSet(viewsets.ModelViewSet):
    """list / retrieve / create only — scans are immutable once created."""

    http_method_names = ["get", "post", "head", "options"]
    queryset = Scan.objects.all()
    parser_classes = [MultiPartParser]

    def get_serializer_class(self):
        if self.action == "create":
            return ScanCreateSerializer
        if self.action == "list":
            return ScanListSerializer
        return ScanDetailSerializer

    def create(self, request, *args, **kwargs):
        serializer = ScanCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        scan = Scan.objects.create(
            source_file=serializer.validated_data["source_file"],
            document_type=serializer.validated_data["document_type"],
        )
        process_scan.delay(scan.pk)

        output = ScanDetailSerializer(scan, context={"request": request})
        return Response(output.data, status=status.HTTP_202_ACCEPTED)
```

- [ ] **Step 5: Run tests to verify they pass**

```bash
cd backend
venv/bin/python manage.py test scans.tests.test_views -v 2
```

Expected: `OK` (2 tests).

- [ ] **Step 6: Run the full backend test suite to confirm no regressions**

```bash
cd backend
venv/bin/python manage.py test scans -v 2
```

Expected: all tests across `test_parsers`, `test_pdf`, `test_preprocess`, `test_engine`, `test_models`, `test_tasks`, `test_views` pass.

- [ ] **Step 7: Commit**

```bash
git add backend/scans/serializers.py backend/scans/views.py backend/scans/tests/test_views.py
git commit -m "feat: make scan creation async — return 202 pending, queue process_scan"
```

---

### Task 9: Docker/infra — Redis service, Celery worker, tesseract binary

**Files:**
- Modify: `backend/Dockerfile`
- Modify: `docker-compose.yml`

**Interfaces:**
- Produces: a `redis` service and a `worker` service in `docker-compose.yml`; a `backend` image with `tesseract-ocr` installed and no more PaddleOCR system libs.

- [ ] **Step 1: Update `backend/Dockerfile`**

```dockerfile
FROM python:3.11-slim

# tesseract-ocr provides the OCR engine binary pytesseract calls into.
# libglib2.0-0/libsm6/libxext6 are needed by opencv-python-headless.
RUN apt-get update && apt-get install -y --no-install-recommends \
    tesseract-ocr \
    libglib2.0-0 \
    libsm6 \
    libxext6 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 8000

CMD ["python", "manage.py", "runserver", "0.0.0.0:8000"]
```

- [ ] **Step 2: Update `docker-compose.yml`**

```yaml
services:
  redis:
    image: redis:7-alpine
    ports:
      - "6379:6379"

  backend:
    build: ./backend
    ports:
      - "8000:8000"
    volumes:
      - ./backend:/app
      - backend_media:/app/media
    env_file:
      - ./backend/.env
    environment:
      - CORS_ALLOWED_ORIGINS=http://localhost:3000
      - CELERY_BROKER_URL=redis://redis:6379/0
    depends_on:
      - redis

  worker:
    build: ./backend
    command: celery -A config worker -l info
    volumes:
      - ./backend:/app
      - backend_media:/app/media
    env_file:
      - ./backend/.env
    environment:
      - CELERY_BROKER_URL=redis://redis:6379/0
    depends_on:
      - redis

  frontend:
    build: ./frontend
    ports:
      - "3000:3000"
    volumes:
      - ./frontend:/app
      - /app/node_modules
      - /app/.next
    environment:
      - NEXT_PUBLIC_API_BASE_URL=http://localhost:8000
    depends_on:
      - backend

volumes:
  backend_media:
```

- [ ] **Step 3: Verify the compose file is syntactically valid**

```bash
docker compose config --quiet
```

Expected: no output, exit code 0. (This only validates syntax/interpolation — it does not build images. A full `docker compose build backend` is a slower, optional sanity check the user can run separately.)

- [ ] **Step 4: Commit**

```bash
git add backend/Dockerfile docker-compose.yml
git commit -m "chore: add Redis + Celery worker services, swap PaddleOCR libs for tesseract-ocr"
```

---

### Task 10: Frontend — accept PDF uploads

**Files:**
- Modify: `frontend/src/components/upload/DropzoneUploader.tsx`
- Modify: `frontend/src/lib/api.ts`

**Interfaces:**
- Consumes: Task 8's API contract (`multipart field "file"`, `202` response).
- Produces: `uploadScan(file, documentType)` now sends the field as `file`. `DropzoneUploader` accepts `application/pdf` and shows a non-image placeholder for PDF selections (since `next/image` can't render a PDF as a raster preview).

There's no test framework in this repo's frontend — verify via TypeScript type-checking and a manual browser check (Step 4).

- [ ] **Step 1: Update `frontend/src/lib/api.ts`**

Change the `uploadScan` function's form field name:

```typescript
export async function uploadScan(file: File, documentType: DocumentType): Promise<ScanDetail> {
  const formData = new FormData();
  formData.append("file", file);
  formData.append("document_type", documentType);

  const response = await fetch(`${API_BASE_URL}/api/scans/`, {
    method: "POST",
    body: formData,
  });

  if (!response.ok) {
    await parseErrorResponse(response);
  }

  return response.json();
}
```

(Only the `formData.append("file", file)` line changes — everything else in `api.ts` stays as-is.)

- [ ] **Step 2: Update `frontend/src/components/upload/DropzoneUploader.tsx`**

Change the accepted types constant:

```typescript
const ACCEPTED_TYPES = ["image/jpeg", "image/png", "image/webp", "application/pdf"];
```

Replace the preview-rendering block (the `{previewUrl ? (...) : (...)}` JSX) with a PDF-aware version:

```tsx
      {file?.type === "application/pdf" ? (
        <div className="flex h-40 w-full max-w-sm flex-col items-center justify-center gap-2 rounded-sm border border-ink-line text-sm text-ink-muted">
          <span className="font-display text-xs uppercase tracking-[0.15em]">PDF selected</span>
          <span className="truncate px-4">{file.name}</span>
        </div>
      ) : previewUrl ? (
        <div className="relative h-40 w-full max-w-sm overflow-hidden rounded-sm border border-ink-line">
          <Image src={previewUrl} alt="Selected document preview" fill unoptimized className="object-contain" />
        </div>
      ) : (
        <>
          <p className="font-display text-sm uppercase tracking-[0.15em] text-ink-text">
            Place document in frame
          </p>
          <p className="text-sm text-ink-muted">Drop an image or PDF here, or click to browse</p>
          <p className="font-display text-[10px] uppercase tracking-[0.15em] text-ink-muted/70">
            JPEG · PNG · WEBP · PDF — up to 10MB
          </p>
        </>
      )}
```

- [ ] **Step 3: Type-check**

```bash
cd frontend
npx tsc --noEmit
```

Expected: no errors.

- [ ] **Step 4: Manual verification**

Run `npm run dev` in `frontend/`, open the upload page, and confirm: (a) selecting a `.pdf` file is accepted and shows the "PDF selected" placeholder with the filename, (b) selecting a `.jpg`/`.png` still shows the image preview as before, (c) selecting an unsupported type (e.g. `.txt`) is silently ignored by the dropzone, matching existing behavior.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/lib/api.ts frontend/src/components/upload/DropzoneUploader.tsx
git commit -m "feat: accept PDF uploads in the dropzone and API client"
```

---

### Task 11: Frontend — poll for async results and show a pending state

**Files:**
- Modify: `frontend/src/hooks/useUploadScan.ts`
- Modify: `frontend/src/components/results/ExtractedFieldsCard.tsx`

**Interfaces:**
- Consumes: Task 8's `202`/`pending` contract, `lib/api.ts`'s existing `getScan(id)` (unchanged signature).
- Produces: `useUploadScan().submit()` now polls until the scan reaches a terminal status before resolving to `"done"`. `ExtractedFieldsCard` renders a "Processing…" placeholder instead of an empty image/field list when `scan.status === "pending"`.

- [ ] **Step 1: Update `frontend/src/hooks/useUploadScan.ts`**

```typescript
"use client";

import { useState } from "react";
import { ApiError, getScan, uploadScan } from "@/lib/api";
import type { DocumentType, ScanDetail } from "@/lib/types";

const POLL_INTERVAL_MS = 2000;
const TERMINAL_STATUSES: ScanDetail["status"][] = ["success", "low_confidence", "failed"];

interface UploadState {
  status: "idle" | "processing" | "done" | "error";
  scan: ScanDetail | null;
  errorMessage: string | null;
}

function wait(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

export function useUploadScan() {
  const [state, setState] = useState<UploadState>({
    status: "idle",
    scan: null,
    errorMessage: null,
  });

  async function pollUntilDone(id: number): Promise<ScanDetail> {
    for (;;) {
      await wait(POLL_INTERVAL_MS);
      const scan = await getScan(id);
      if (TERMINAL_STATUSES.includes(scan.status)) {
        return scan;
      }
    }
  }

  async function submit(file: File, documentType: DocumentType) {
    setState({ status: "processing", scan: null, errorMessage: null });
    try {
      const created = await uploadScan(file, documentType);
      const finalScan = TERMINAL_STATUSES.includes(created.status)
        ? created
        : await pollUntilDone(created.id);
      setState({ status: "done", scan: finalScan, errorMessage: null });
    } catch (error) {
      const message = error instanceof ApiError ? error.message : "Upload failed. Please try again.";
      setState({ status: "error", scan: null, errorMessage: message });
    }
  }

  function reset() {
    setState({ status: "idle", scan: null, errorMessage: null });
  }

  return { ...state, submit, reset };
}
```

- [ ] **Step 2: Update `frontend/src/components/results/ExtractedFieldsCard.tsx`**

Guard the image preview and the fields panel against a still-`pending` scan (relevant when someone opens `/scans/{id}` directly while it's still processing — that page doesn't poll):

```tsx
import Image from "next/image";
import { resolveImageUrl } from "@/lib/api";
import { DOCUMENT_TYPE_LABELS, FIELD_LABELS, type ScanDetail } from "@/lib/types";
import { Card } from "@/components/ui/Card";
import { ConfidenceBadge } from "./ConfidenceBadge";
import { FieldRow } from "./FieldRow";

const STATUS_STAMP_TEXT: Record<ScanDetail["status"], string> = {
  success: "verified",
  low_confidence: "low confidence",
  failed: "unreadable",
  pending: "processing",
};

export function ExtractedFieldsCard({ scan }: { scan: ScanDetail }) {
  const fieldEntries = Object.entries(scan.extracted_fields);
  const isPending = scan.status === "pending";

  return (
    <div className="grid gap-6 md:grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)]">
      <Card surface="paper" className="flex flex-col gap-3 p-4">
        <div className="relative aspect-[3/2] w-full overflow-hidden rounded-sm border border-paper-line bg-paper-line/30">
          {scan.image ? (
            <Image
              src={resolveImageUrl(scan.image)}
              alt="Uploaded document"
              fill
              unoptimized
              className="object-contain"
            />
          ) : (
            <div className="flex h-full w-full items-center justify-center text-sm text-paper-muted">
              Processing…
            </div>
          )}
        </div>
        <p className="font-display text-[10px] uppercase tracking-[0.15em] text-paper-muted">
          {DOCUMENT_TYPE_LABELS[scan.document_type]} · scan #{scan.id}
        </p>
      </Card>

      <Card surface="ink" className="flex flex-col gap-4 p-6">
        <div className="flex items-center justify-between">
          <p className="font-display text-[10px] uppercase tracking-[0.2em] text-ink-muted">
            Readout
          </p>
          <ConfidenceBadge
            confidence={scan.overall_confidence}
            label={STATUS_STAMP_TEXT[scan.status]}
            size="lg"
          />
        </div>

        {scan.status === "failed" ? (
          <p className="text-sm text-ink-muted">{scan.error_message || "OCR processing failed."}</p>
        ) : isPending ? (
          <p className="text-sm text-ink-muted">Still processing this document…</p>
        ) : (
          <Card surface="paper" className="p-4">
            {fieldEntries.map(([key, field]) => (
              <FieldRow key={key} label={FIELD_LABELS[key] ?? key} field={field} />
            ))}
          </Card>
        )}
      </Card>
    </div>
  );
}
```

- [ ] **Step 3: Type-check**

```bash
cd frontend
npx tsc --noEmit
```

Expected: no errors.

- [ ] **Step 4: Manual verification**

With `redis-server` running, the Django dev server running, and a Celery worker running (`cd backend && venv/bin/celery -A config worker -l info`), run `npm run dev` in `frontend/` and: (a) upload a JPEG/PNG of a document — confirm the UI shows the "processing" spinner, then resolves to results within a few seconds; (b) upload a PDF — confirm the same; (c) navigate directly to `/scans/{id}` for a scan you know is still pending (e.g. stop the worker, upload, then visit the detail page) and confirm it shows "Processing…" instead of a broken image or empty field list.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/hooks/useUploadScan.ts frontend/src/components/results/ExtractedFieldsCard.tsx
git commit -m "feat: poll for async scan results and show a pending state"
```
