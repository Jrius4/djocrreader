"""API-level tests for the upload endpoint.

These deliberately cover only the paths that reject before OCR runs, so the
suite stays runnable without a tesseract binary installed.
"""
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from scans.models import Scan
from scans.serializers import MAX_UPLOAD_SIZE_BYTES

from .fixtures.pdf_fixtures import build_pdf_bytes
from .fixtures.text_image import render_text_image_bytes

URL = "/api/scans/"


def _upload(name, content=b"x", content_type="image/jpeg"):
    return SimpleUploadedFile(name, content, content_type=content_type)


def _image_upload(name="id.png"):
    return _upload(name, render_text_image_bytes(["ID No: CM123"]), "image/png")


class AuthenticatedApiTestCase(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="scanner")
        self.client.force_login(self.user)


class UploadValidationTests(AuthenticatedApiTestCase):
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

    def test_rejects_corrupt_pdf_before_persistence(self):
        response = self.client.post(
            URL,
            {"file": _upload("doc.pdf", b"not a real pdf", "application/pdf"),
             "document_type": "drivers_license"},
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("readable PDF", response.json()["file"][0])
        self.assertEqual(Scan.objects.count(), 0)

    def test_rejects_extension_content_mismatch(self):
        response = self.client.post(
            URL,
            {
                "file": _image_upload("id.jpg"),
                "document_type": "national_id",
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("do not match", response.json()["file"][0])

    @patch("scans.serializers.MAX_IMAGE_PIXELS", 100)
    def test_rejects_image_with_excessive_dimensions(self):
        response = self.client.post(
            URL,
            {
                "file": _image_upload(),
                "document_type": "national_id",
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("dimensions are too large", response.json()["file"][0])

    def test_rejects_pdf_with_too_many_pages(self):
        pdf = build_pdf_bytes([[] for _ in range(5)])
        response = self.client.post(
            URL,
            {
                "file": _upload("doc.pdf", pdf, "application/pdf"),
                "document_type": "national_id",
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("at most 4 pages", response.json()["file"][0])

    def test_rejects_json_body(self):
        response = self.client.post(
            URL, {"document_type": "national_id"}, content_type="application/json"
        )
        self.assertEqual(response.status_code, 415)


class BackSideUploadTests(AuthenticatedApiTestCase):
    def test_back_file_is_optional(self):
        """Front-only uploads must keep working — the back is additive."""
        response = self.client.post(
            URL, {"file": _image_upload(), "document_type": "national_id"}
        )
        self.assertNotIn(response.status_code, (415,))
        self.assertNotIn("back_file", response.json())

    def test_back_file_is_validated_like_the_front(self):
        response = self.client.post(
            URL,
            {
                "file": _image_upload(),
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
                "file": _image_upload(),
                "back_file": _upload("big.jpg", b"x" * (MAX_UPLOAD_SIZE_BYTES + 1)),
                "document_type": "national_id",
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("smaller than 10MB", response.json()["back_file"][0])


class ReadOnlyEndpointTests(AuthenticatedApiTestCase):
    def test_list_is_paginated(self):
        response = self.client.get(URL)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            sorted(response.json().keys()), ["count", "next", "previous", "results"]
        )

    def test_update_is_not_allowed(self):
        scan = Scan.objects.create(
            owner=self.user,
            file="scans/x.jpg",
            document_type="national_id",
        )
        response = self.client.patch(f"{URL}{scan.pk}/")
        self.assertEqual(response.status_code, 405)


class AuthenticationTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(username="owner")
        self.other_user = user_model.objects.create_user(username="other")
        self.scan = Scan.objects.create(
            owner=self.user,
            file="scans/owner.png",
            document_type="national_id",
        )

    def test_unauthenticated_requests_are_rejected(self):
        response = self.client.get(URL)

        self.assertEqual(response.status_code, 401)

    def test_non_staff_users_only_see_their_own_scans(self):
        Scan.objects.create(
            owner=self.other_user,
            file="scans/other.png",
            document_type="national_id",
        )
        self.client.force_login(self.user)

        response = self.client.get(URL)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [result["id"] for result in response.json()["results"]],
            [self.scan.pk],
        )

    def test_other_users_scan_returns_not_found(self):
        self.client.force_login(self.other_user)

        response = self.client.get(f"{URL}{self.scan.pk}/")

        self.assertEqual(response.status_code, 404)

    def test_staff_users_can_access_legacy_unowned_scans(self):
        staff = get_user_model().objects.create_user(
            username="staff",
            is_staff=True,
        )
        legacy_scan = Scan.objects.create(
            file="scans/legacy.png",
            document_type="national_id",
        )
        self.client.force_login(staff)

        response = self.client.get(f"{URL}{legacy_scan.pk}/")

        self.assertEqual(response.status_code, 200)

    @patch("scans.views._read_document", return_value=({}, []))
    def test_created_scan_is_owned_by_authenticated_user(self, _read_document):
        self.client.force_login(self.user)

        response = self.client.post(
            URL,
            {
                "file": _image_upload(),
                "document_type": "national_id",
            },
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(Scan.objects.get(pk=response.json()["id"]).owner, self.user)


class DownloadAuthorizationTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(username="owner")
        self.other_user = user_model.objects.create_user(username="other")
        self.scan = Scan.objects.create(
            owner=self.user,
            file=_image_upload(),
            document_type="national_id",
        )
        self.addCleanup(self.scan.file.delete, save=False)

    def test_owner_can_download_scan_file(self):
        self.client.force_login(self.user)

        response = self.client.get(f"{URL}{self.scan.pk}/front-file/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Disposition"].split(";")[0], "attachment")

    def test_other_user_cannot_download_scan_file(self):
        self.client.force_login(self.other_user)

        response = self.client.get(f"{URL}{self.scan.pk}/front-file/")

        self.assertEqual(response.status_code, 404)

    def test_unauthenticated_download_is_rejected(self):
        response = self.client.get(f"{URL}{self.scan.pk}/front-file/")

        self.assertEqual(response.status_code, 401)
