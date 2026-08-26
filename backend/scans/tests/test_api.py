"""API-level tests for the upload endpoint.

These deliberately cover only the paths that reject before OCR runs, so the
suite stays runnable without a tesseract binary installed.
"""
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from .support import IsolatedMediaMixin

from scans.models import ExtractionRun, Scan, ScanField
from scans.serializers import MAX_UPLOAD_SIZE_BYTES

URL = "/api/scans/"


def _upload(name, content=b"x", content_type="image/jpeg"):
    return SimpleUploadedFile(name, content, content_type=content_type)


class UploadValidationTests(IsolatedMediaMixin, TestCase):
    def test_rejects_missing_file(self):
        response = self.client.post(URL, {"document_type": "national_id"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("file", response.json())

    def test_rejects_unknown_document_type(self):
        response = self.client.post(
            URL, {"file": _upload("id.jpg"), "document_type": "passport"}
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("document_type", response.json())

    def test_rejects_unsupported_extension(self):
        response = self.client.post(
            URL,
            {"file": _upload("notes.txt", content_type="text/plain"),
             "document_type": "national_id"},
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("file", response.json())
        self.assertIn("Accepted types", response.json()["file"][0])

    def test_rejects_oversized_file(self):
        oversized = _upload("big.jpg", b"x" * (MAX_UPLOAD_SIZE_BYTES + 1))
        response = self.client.post(
            URL, {"file": oversized, "document_type": "national_id"}
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("smaller than 10MB", response.json()["file"][0])

    def test_accepts_pdf_extension_past_validation(self):
        """A .pdf must clear serializer validation — it fails later, in OCR."""
        response = self.client.post(
            URL,
            {"file": _upload("doc.pdf", b"not a real pdf", "application/pdf"),
             "document_type": "drivers_license"},
        )
        # Reaches the OCR stage, where PdfRenderError maps to a 400 with a
        # readable message rather than a 500 stack trace.
        self.assertEqual(response.status_code, 400)
        body = response.json()
        self.assertEqual(body["error"], "invalid_document")
        self.assertIn("readable PDF", body["message"])
        # The failed scan is still recorded, and its id is returned so the
        # client can link to it.
        self.assertEqual(Scan.objects.get(pk=body["scan_id"]).status, "failed")

    def test_rejects_json_body(self):
        response = self.client.post(
            URL, {"document_type": "national_id"}, content_type="application/json"
        )
        self.assertEqual(response.status_code, 415)


class BackSideUploadTests(IsolatedMediaMixin, TestCase):
    def test_back_file_is_optional(self):
        """Front-only uploads must keep working — the back is additive."""
        response = self.client.post(
            URL, {"file": _upload("id.jpg"), "document_type": "national_id"}
        )
        # Reaches OCR (fails on the fake image), so validation accepted a
        # payload with no back_file at all.
        self.assertNotIn(response.status_code, (415,))
        self.assertNotIn("back_file", response.json())

    def test_back_file_is_validated_like_the_front(self):
        response = self.client.post(
            URL,
            {
                "file": _upload("id.jpg"),
                "back_file": _upload("notes.txt", content_type="text/plain"),
                "document_type": "national_id",
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("back_file", response.json())
        self.assertIn("Accepted types", response.json()["back_file"][0])

    def test_oversized_back_file_is_rejected(self):
        response = self.client.post(
            URL,
            {
                "file": _upload("id.jpg"),
                "back_file": _upload("big.jpg", b"x" * (MAX_UPLOAD_SIZE_BYTES + 1)),
                "document_type": "national_id",
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("smaller than 10MB", response.json()["back_file"][0])


class ReadOnlyEndpointTests(TestCase):
    def test_list_is_paginated(self):
        response = self.client.get(URL)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            sorted(response.json().keys()), ["count", "next", "previous", "results"]
        )

    def test_detail_returns_the_full_contract(self):
        """Covers the viewset's prefetch path, which the list view skips."""
        scan = Scan.objects.create(file="scans/x.jpg", document_type="national_id")
        run = ExtractionRun.objects.create(
            scan=scan, engine="tesseract", status="success", overall_confidence=0.9,
            processing_time_ms=42,
        )
        ScanField.objects.create(
            run=run, key="id_number", value="CM1", confidence=0.9,
            matched_by="keyword", side="front",
        )

        response = self.client.get(f"{URL}{scan.pk}/")

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(
            sorted(body.keys()),
            ["back_file", "created_at", "document_type", "error_message",
             "extracted_fields", "file", "id", "overall_confidence",
             "processing_time_ms", "raw_ocr_text", "status"],
        )
        # Derived from the primary run, not stored on the scan.
        self.assertEqual(body["overall_confidence"], 0.9)
        self.assertEqual(body["processing_time_ms"], 42)
        self.assertEqual(body["extracted_fields"]["id_number"]["value"], "CM1")

    def test_detail_of_a_scan_with_no_run_still_serializes(self):
        scan = Scan.objects.create(file="scans/x.jpg", document_type="national_id")

        response = self.client.get(f"{URL}{scan.pk}/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["extracted_fields"], {})
        self.assertIsNone(response.json()["overall_confidence"])

    def test_update_is_not_allowed(self):
        scan = Scan.objects.create(file="scans/x.jpg", document_type="national_id")
        response = self.client.patch(f"{URL}{scan.pk}/")
        self.assertEqual(response.status_code, 405)
