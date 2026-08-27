"""End-to-end, opt-in verification for the local and GLM OCR stacks.

The fixtures are generated in memory and contain no personal data.  Local
OpenCV/Tesseract checks always run; calls that can reach the paid GLM endpoint
are gated behind ``--live-glm``.
"""

import io
import statistics
import time
import uuid
from dataclasses import dataclass

import httpx
import numpy as np
import pymupdf
from PIL import Image
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from scans.models import Scan
from scans.ocr.engines import tesseract
from scans.ocr.pdf import render_pdf_pages
from scans.ocr.preprocess import preprocess_for_ocr
from vision.models import VisionRead
from vision.readers import glm


EXPECTED_FIELDS = {
    "full_name": "SAFETY TESTER",
    "id_number": "CM12345678AB9C",
    "date_of_birth": "12/05/1990",
}
SINGLE_PAGE_LINES = (
    "OCR STACK VERIFICATION",
    "FULL NAME: SAFETY TESTER",
    "ID NO: CM12345678AB9C",
    "DATE OF BIRTH: 12/05/1990",
)
PAGE_ONE_LINES = (
    "OCR VERIFICATION PAGE ONE",
    "FULL NAME: SAFETY TESTER",
    "DATE OF BIRTH: 12/05/1990",
)
PAGE_TWO_LINES = (
    "OCR VERIFICATION PAGE TWO",
    "ID NO: CM12345678AB9C",
)


@dataclass(frozen=True)
class Fixtures:
    token: str
    png: bytes
    pdf: bytes
    two_page_pdf: bytes


def _render_text_image(lines, width=720, height=440):
    """Render high-contrast text with PyMuPDF's bundled Helvetica font."""
    document = pymupdf.open()
    page = document.new_page(width=width * 72 / 200, height=height * 72 / 200)
    y = 35
    for line in lines:
        page.insert_text((12, y), line, fontname="helv", fontsize=16)
        y += 34
    pixmap = page.get_pixmap(dpi=200, alpha=False)
    image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
    document.close()
    return image


def _png_bytes(image):
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _pdf_from_images(images):
    """Embed raster pages at 200 DPI so PDF and PNG inputs are equivalent."""
    document = pymupdf.open()
    for image in images:
        page = document.new_page(
            width=image.width * 72 / 200,
            height=image.height * 72 / 200,
        )
        page.insert_image(page.rect, stream=_png_bytes(image))
    payload = document.tobytes(deflate=True)
    document.close()
    return payload


def build_fixtures(token=None):
    """Return privacy-safe PNG, one-page PDF, and two-page PDF bytes."""
    token = token or uuid.uuid4().hex[:12]
    single = _render_text_image(SINGLE_PAGE_LINES)
    page_one = _render_text_image(PAGE_ONE_LINES)
    page_two = _render_text_image(PAGE_TWO_LINES)
    return Fixtures(
        token=token,
        png=_png_bytes(single),
        pdf=_pdf_from_images([single]),
        two_page_pdf=_pdf_from_images([page_one, page_two]),
    )


class Command(BaseCommand):
    help = (
        "Verify OpenCV/Tesseract locally and, with --live-glm, benchmark "
        "equivalent image and PDF requests through the GLM HTTP API."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--live-glm",
            action="store_true",
            help="Allow live, potentially billable GLM requests.",
        )
        parser.add_argument(
            "--runs",
            type=int,
            default=3,
            help="Number of alternating PNG/PDF benchmark pairs (default: 3).",
        )
        parser.add_argument(
            "--api-base-url",
            default="http://127.0.0.1:8034",
            help="Django API origin visible from this process.",
        )
        parser.add_argument(
            "--wake-timeout",
            type=float,
            default=90.0,
            help="Maximum seconds to poll the GLM wake endpoint (default: 90).",
        )
        parser.add_argument(
            "--keep-results",
            action="store_true",
            help="Keep the synthetic VisionRead rows and uploaded media.",
        )

    def handle(self, *args, **options):
        if options["runs"] < 1:
            raise CommandError("--runs must be at least 1.")
        if options["wake_timeout"] <= 0:
            raise CommandError("--wake-timeout must be greater than zero.")

        fixtures = build_fixtures()
        local_ms = self._run_local_checks(fixtures)
        self.stdout.write(self.style.SUCCESS(
            "Local OpenCV deskew/binarization and Tesseract OCR passed; "
            "PDF render/encode took {:.1f} ms.".format(local_ms)
        ))

        if not options["live_glm"]:
            self.stdout.write(
                "Live GLM checks skipped. Re-run with --live-glm to allow paid calls."
            )
            return

        created_ids = set()
        try:
            self._run_live_checks(
                fixtures=fixtures,
                runs=options["runs"],
                api_base_url=options["api_base_url"],
                wake_timeout=options["wake_timeout"],
                created_ids=created_ids,
            )
        finally:
            if options["keep_results"]:
                if created_ids:
                    self.stdout.write(
                        "Kept synthetic VisionRead rows: {}".format(
                            ", ".join(str(pk) for pk in sorted(created_ids))
                        )
                    )
            else:
                self._cleanup(created_ids)

    def _run_local_checks(self, fixtures):
        image = Image.open(io.BytesIO(fixtures.png)).convert("RGB")
        # A small rotation ensures the deskew branch does real work before the
        # adaptive threshold verifies the binary output.
        skewed = image.rotate(3, resample=Image.Resampling.BICUBIC, fillcolor="white")
        binary = preprocess_for_ocr(skewed)
        if binary.dtype != np.uint8 or binary.shape != (image.height, image.width):
            raise CommandError("OpenCV preprocessing returned an unexpected array.")
        values = set(int(value) for value in np.unique(binary))
        if not values or not values.issubset({0, 255}) or len(values) != 2:
            raise CommandError("OpenCV preprocessing did not produce a binary image.")

        lines = tesseract.run(image)
        classical_text = " ".join(line.get("text", "") for line in lines).upper()
        # Use words for the local smoke assertion. Exact long alphanumeric
        # transcription is the stronger live-GLM assertion below; Tesseract's
        # purpose here is to prove the binary and wrapper are operational.
        for marker in ("OCR STACK", "SAFETY TESTER"):
            if marker not in classical_text:
                raise CommandError(
                    "Tesseract did not recognize the synthetic {} marker.".format(marker)
                )

        started = time.monotonic()
        pages = render_pdf_pages(fixtures.pdf, dpi=200)
        if len(pages) != 1:
            raise CommandError("The synthetic one-page PDF did not render one page.")
        max_edge = int(getattr(settings, "GLM_OCR_MAX_EDGE_PX", 2000))
        encoded = glm.encode_image(pages[0], max_edge)
        local_ms = (time.monotonic() - started) * 1000
        if not encoded.startswith("data:image/png;base64,"):
            raise CommandError("The rendered PDF page was not encoded as a PNG data URL.")
        if local_ms >= 250:
            raise CommandError(
                "Local PDF render/encode took {:.1f} ms; required <250 ms.".format(local_ms)
            )
        return local_ms

    def _run_live_checks(self, fixtures, runs, api_base_url, wake_timeout, created_ids):
        base_url = api_base_url.rstrip("/")
        request_timeout = max(
            30.0,
            float(getattr(settings, "GLM_OCR_TIMEOUT", 300)) + 30.0,
        )
        with httpx.Client(timeout=request_timeout) as client:
            self._wait_until_ready(client, base_url, wake_timeout)
            self.stdout.write("GLM wake probe passed; starting warm benchmark.")

            timings = {"PNG": [], "PDF": []}
            for run_number in range(1, runs + 1):
                for label, filename, payload, content_type in (
                    ("PNG", "ocr-stack-{}.png".format(fixtures.token), fixtures.png, "image/png"),
                    ("PDF", "ocr-stack-{}.pdf".format(fixtures.token), fixtures.pdf, "application/pdf"),
                ):
                    body, elapsed_ms = self._submit(
                        client, base_url, filename, payload, content_type, created_ids
                    )
                    self._validate_result(
                        body,
                        expected_pages=1,
                        markers=("OCR STACK VERIFICATION", "SAFETY TESTER"),
                        expected_fields=EXPECTED_FIELDS,
                    )
                    self._validate_persisted(body)
                    timings[label].append(elapsed_ms)
                    self.stdout.write(
                        "Warm run {} {} passed in {:.1f} ms.".format(
                            run_number, label, elapsed_ms
                        )
                    )

            image_median = statistics.median(timings["PNG"])
            pdf_median = statistics.median(timings["PDF"])
            if pdf_median > image_median * 1.25:
                raise CommandError(
                    "Warm PDF median {:.1f} ms exceeded 1.25x image median "
                    "{:.1f} ms.".format(pdf_median, image_median)
                )

            body, _elapsed_ms = self._submit(
                client,
                base_url,
                "ocr-stack-two-page-{}.pdf".format(fixtures.token),
                fixtures.two_page_pdf,
                "application/pdf",
                created_ids,
            )
            self._validate_result(
                body,
                expected_pages=2,
                markers=("OCR VERIFICATION PAGE ONE", "OCR VERIFICATION PAGE TWO"),
                expected_fields=EXPECTED_FIELDS,
            )
            self._validate_persisted(body)
            pages = body["raw_markdown"]
            if [page.get("page_number") for page in pages] != [1, 2]:
                raise CommandError("Two-page PDF page order was not preserved.")
            if [page.get("label") for page in pages] != ["Front p1", "Front p2"]:
                raise CommandError("Two-page PDF labels do not preserve page order.")

        self.stdout.write(self.style.SUCCESS(
            "Live GLM verification passed: PNG median {:.1f} ms, PDF median "
            "{:.1f} ms ({:.2f}x), and two-page ordering/merge passed.".format(
                image_median,
                pdf_median,
                pdf_median / image_median if image_median else 1.0,
            )
        ))

    def _wait_until_ready(self, client, base_url, timeout_seconds):
        deadline = time.monotonic() + timeout_seconds
        url = base_url + "/api/vision/readers/glm/wake/"
        last_message = ""
        while True:
            try:
                response = client.post(url)
                body = response.json()
            except (httpx.HTTPError, ValueError) as exc:
                body = {}
                last_message = "wake endpoint returned {}".format(type(exc).__name__)
            else:
                if response.status_code != 200:
                    last_message = "wake endpoint returned HTTP {}".format(
                        response.status_code
                    )
                elif not body.get("available", False):
                    raise CommandError(
                        "GLM reader is unavailable: {}".format(
                            body.get("message") or "check GLM_OCR_URL and GLM_OCR_API_KEY"
                        )
                    )
                elif body.get("key_rejected"):
                    raise CommandError(
                        "GLM wake probe rejected the API key. Rotate the Modal "
                        "secret and GLM_OCR_API_KEY, then redeploy."
                    )
                elif body.get("woke"):
                    return
                else:
                    last_message = body.get("message") or "model is still warming"

            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise CommandError(
                    "GLM did not become ready within {:.0f}s ({})".format(
                        timeout_seconds, last_message
                    )
                )
            time.sleep(min(2.0, remaining))

    def _submit(self, client, base_url, filename, payload, content_type, created_ids):
        started = time.monotonic()
        response = client.post(
            base_url + "/api/vision/reads/",
            data={"document_type": Scan.DocumentType.NATIONAL_ID, "reader": "glm"},
            files={"file": (filename, payload, content_type)},
        )
        elapsed_ms = (time.monotonic() - started) * 1000
        try:
            body = response.json()
        except ValueError as exc:
            raise CommandError(
                "GLM submission returned HTTP {} without JSON.".format(response.status_code)
            ) from exc

        read_id = body.get("id") or body.get("read_id")
        if isinstance(read_id, int):
            created_ids.add(read_id)
        if response.status_code != 201:
            raise CommandError(
                "GLM submission failed with HTTP {} ({}).".format(
                    response.status_code, body.get("error") or "unknown error"
                )
            )
        return body, elapsed_ms

    def _validate_result(self, body, expected_pages, markers, expected_fields):
        pages = body.get("raw_markdown")
        if not isinstance(pages, list) or len(pages) != expected_pages:
            raise CommandError(
                "Expected {} persisted OCR page(s), got {}.".format(
                    expected_pages, len(pages) if isinstance(pages, list) else "none"
                )
            )
        if any(not str(page.get("markdown") or "").strip() for page in pages):
            raise CommandError("GLM returned an empty OCR page.")

        # Markers are checked against the model's verbatim answer, not against
        # `raw_ocr_text`. That field is derived: pipeline.py builds it from the
        # label/value line records that field extraction returns, so a standalone
        # title line ("OCR STACK VERIFICATION") is legitimately dropped from it.
        # Asserting a document title against it fails a perfectly good read.
        text = "\n".join(str(page.get("markdown") or "") for page in pages).upper()
        positions = []
        for marker in markers:
            position = text.find(marker.upper())
            if position < 0:
                raise CommandError("GLM OCR text is missing marker {!r}.".format(marker))
            positions.append(position)
        if positions != sorted(positions):
            raise CommandError("GLM OCR text did not preserve page marker order.")

        fields = body.get("extracted_fields") or {}
        for key, expected in expected_fields.items():
            value = (fields.get(key) or {}).get("value")
            if self._normalize(value) != self._normalize(expected):
                raise CommandError(
                    "Expected extracted field {}={!r}, got {!r}.".format(
                        key, expected, value
                    )
                )

        prompt_tokens = body.get("prompt_tokens")
        completion_tokens = body.get("completion_tokens")
        if not isinstance(prompt_tokens, int) or prompt_tokens <= 0:
            raise CommandError("GLM response did not record prompt token usage.")
        if not isinstance(completion_tokens, int) or completion_tokens <= 0:
            raise CommandError("GLM response did not record completion token usage.")
        if not isinstance(body.get("processing_time_ms"), int):
            raise CommandError("GLM response did not record processing time.")

    def _validate_persisted(self, body):
        try:
            read = VisionRead.objects.prefetch_related("pages", "fields").get(
                pk=body["id"]
            )
        except (KeyError, VisionRead.DoesNotExist) as exc:
            raise CommandError("The successful GLM read was not persisted.") from exc
        if read.processing_time_ms != body["processing_time_ms"]:
            raise CommandError("Persisted processing time differs from the API response.")
        if read.prompt_tokens != body["prompt_tokens"]:
            raise CommandError("Persisted prompt token usage differs from the API response.")
        if read.completion_tokens != body["completion_tokens"]:
            raise CommandError("Persisted completion token usage differs from the API response.")
        if read.pages.count() != len(body["raw_markdown"]):
            raise CommandError("Persisted page count differs from the API response.")
        if any(page.latency_ms is None for page in read.pages.all()):
            raise CommandError("A persisted page is missing GLM latency data.")

    def _cleanup(self, created_ids):
        if not created_ids:
            return
        queryset = VisionRead.objects.filter(pk__in=created_ids)
        reads = list(queryset)
        for read in reads:
            for field_file in (read.file, read.back_file):
                if field_file and field_file.name:
                    try:
                        field_file.storage.delete(field_file.name)
                    except Exception as exc:  # noqa: BLE001 - finish row cleanup
                        self.stderr.write(
                            "Could not remove synthetic media {} ({}).".format(
                                field_file.name, type(exc).__name__
                            )
                        )
        deleted = queryset.count()
        queryset.delete()
        self.stdout.write("Deleted {} synthetic VisionRead row(s) and media.".format(deleted))

    @staticmethod
    def _normalize(value):
        return " ".join(str(value or "").upper().split())
