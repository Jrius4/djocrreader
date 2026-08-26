"""API-level tests for the upload endpoint.

These deliberately cover only the paths that reject before OCR runs, so the
suite stays runnable without a tesseract binary installed.
"""
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from scans.models import Scan
from scans.serializers import MAX_UPLOAD_SIZE_BYTES

URL = "/api/scans/"


def _upload(name, content=b"x", content_type="image/jpeg"):
    return SimpleUploadedFile(name, content, content_type=content_type)


class UploadValidationTests(TestCase):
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


class BackSideUploadTests(TestCase):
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


class ProcessingErrorTests(TestCase):
    def test_unreadable_image_returns_client_error_and_records_failed_scan(self):
        response = self.client.post(
            URL, {"file": _upload("id.jpg"), "document_type": "national_id"}
        )

        self.assertEqual(response.status_code, 400)
        body = response.json()
        self.assertEqual(body["error"], "invalid_document")
        self.assertEqual(
            Scan.objects.get(pk=body["scan_id"]).error_message,
            "Uploaded file is not a readable image.",
        )

    @patch("scans.views._read_document", side_effect=RuntimeError("engine failure"))
    def test_unexpected_processing_error_is_logged(self, _read_document):
        with self.assertLogs("scans.views", level="ERROR") as logs:
            response = self.client.post(
                URL, {"file": _upload("id.jpg"), "document_type": "national_id"}
            )

        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json()["error"], "ocr_failed")
        self.assertTrue(any("OCR processing failed" in entry for entry in logs.output))

    @patch("scans.views._persist", side_effect=RuntimeError("database failure"))
    def test_persistence_error_is_logged_and_propagated(self, _persist):
        with self.assertLogs("scans.views", level="ERROR") as logs:
            with self.assertRaisesRegex(RuntimeError, "database failure"):
                self.client.post(
                    URL, {"file": _upload("id.jpg"), "document_type": "national_id"}
                )

        self.assertTrue(
            any("Failed to persist OCR result" in entry for entry in logs.output)
        )


class ReadOnlyEndpointTests(TestCase):
    def test_list_is_paginated(self):
        response = self.client.get(URL)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            sorted(response.json().keys()), ["count", "next", "previous", "results"]
        )

    def test_update_is_not_allowed(self):
        scan = Scan.objects.create(file="scans/x.jpg", document_type="national_id")
        response = self.client.patch(f"{URL}{scan.pk}/")
        self.assertEqual(response.status_code, 405)
