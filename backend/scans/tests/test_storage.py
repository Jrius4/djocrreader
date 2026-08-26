"""Tests for the relational storage of readings and extracted fields."""
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.test import TestCase

from scans.models import Scan, ScanField, ScanReading
from scans.serializers import ScanDetailSerializer

from .fixtures.text_image import render_text_image_bytes

URL = "/api/scans/"


def make_scan(**kwargs):
    return Scan.objects.create(
        file="scans/x.jpg", document_type="national_id", **kwargs
    )


class ConstraintTests(TestCase):
    def test_a_scan_cannot_hold_the_same_field_twice(self):
        scan = make_scan()
        ScanField.objects.create(scan=scan, key="id_number", value="A")

        with self.assertRaises(IntegrityError), transaction.atomic():
            ScanField.objects.create(scan=scan, key="id_number", value="B")

    def test_a_scan_cannot_hold_the_same_side_and_page_twice(self):
        scan = make_scan()
        ScanReading.objects.create(scan=scan, side="front", page_number=1, text="A")

        with self.assertRaises(IntegrityError), transaction.atomic():
            ScanReading.objects.create(scan=scan, side="front", page_number=1, text="B")

    def test_two_scans_may_share_a_field_key(self):
        ScanField.objects.create(scan=make_scan(), key="id_number", value="A")
        ScanField.objects.create(scan=make_scan(), key="id_number", value="B")

        self.assertEqual(ScanField.objects.filter(key="id_number").count(), 2)

    def test_rows_are_removed_with_their_scan(self):
        scan = make_scan()
        ScanField.objects.create(scan=scan, key="id_number", value="A")
        ScanReading.objects.create(scan=scan, side="front", text="A")

        scan.delete()

        self.assertEqual(ScanField.objects.count(), 0)
        self.assertEqual(ScanReading.objects.count(), 0)


class SerializerDerivationTests(TestCase):
    """The wire shape is rebuilt from rows; it must not drift from the old one."""

    def test_extracted_fields_is_rebuilt_from_rows(self):
        scan = make_scan()
        ScanField.objects.create(
            scan=scan, key="full_name", value="JANE", confidence=0.9,
            matched_by="keyword", side="front",
        )
        ScanField.objects.create(
            scan=scan, key="address", value=None, confidence=0.0,
            matched_by=None, side=None,
        )

        data = ScanDetailSerializer(scan).data

        self.assertEqual(data["extracted_fields"]["full_name"], {
            "value": "JANE", "confidence": 0.9,
            "matched_by": "keyword", "side": "front",
        })
        self.assertEqual(data["extracted_fields"]["address"], {
            "value": None, "confidence": 0.0, "matched_by": None, "side": None,
        })

    def test_a_single_reading_is_not_labelled(self):
        scan = make_scan()
        ScanReading.objects.create(scan=scan, side="front", text="HELLO")

        self.assertEqual(ScanDetailSerializer(scan).data["raw_ocr_text"], "HELLO")

    def test_two_sides_are_labelled(self):
        scan = make_scan()
        ScanReading.objects.create(scan=scan, side="front", text="HELLO")
        ScanReading.objects.create(scan=scan, side="back", text="WORLD")

        text = ScanDetailSerializer(scan).data["raw_ocr_text"]

        self.assertIn("--- Front ---", text)
        self.assertIn("--- Back ---", text)

    def test_multi_page_side_is_labelled_per_page(self):
        scan = make_scan()
        ScanReading.objects.create(scan=scan, side="front", page_number=1, text="A")
        ScanReading.objects.create(scan=scan, side="front", page_number=2, text="B")

        text = ScanDetailSerializer(scan).data["raw_ocr_text"]

        self.assertIn("--- Front p1 ---", text)
        self.assertIn("--- Front p2 ---", text)


class UploadPersistenceTests(TestCase):
    """End-to-end: an upload writes rows, not a JSON blob. Needs tesseract."""

    def setUp(self):
        self.user = get_user_model().objects.create_user(username="scanner")
        self.client.force_login(self.user)

    def _image(self, lines, name):
        return SimpleUploadedFile(
            name, render_text_image_bytes(lines), content_type="image/png"
        )

    def test_upload_stores_a_row_per_field_and_per_side(self):
        response = self.client.post(URL, {
            "file": self._image(
                ["Surname: MUKASA", "ID No: CM12345678AB9C"], "front.png"
            ),
            "back_file": self._image(["Address: 12 KAMPALA ROAD"], "back.png"),
            "document_type": "national_id",
        })
        self.assertEqual(response.status_code, 201)

        scan = Scan.objects.get(pk=response.json()["id"])

        self.assertEqual(scan.owner, self.user)
        # One row per field the parser knows about, found or not.
        self.assertEqual(scan.fields.count(), 6)
        # One reading per side.
        self.assertEqual(
            sorted(scan.readings.values_list("side", flat=True)), ["back", "front"]
        )

        address = scan.fields.get(key="address")
        self.assertEqual(address.value, "12 KAMPALA ROAD")
        self.assertEqual(address.side, "back")

        # And the stored rows are exactly what the API reports.
        self.assertEqual(
            response.json()["extracted_fields"]["address"]["value"], "12 KAMPALA ROAD"
        )

    def test_fields_are_queryable_across_scans(self):
        """The point of the table: look a value up without unpacking JSON."""
        for _ in range(2):
            self.client.post(URL, {
                "file": self._image(["ID No: CM12345678AB9C"], "front.png"),
                "document_type": "national_id",
            })

        matches = ScanField.objects.filter(key="id_number", value="CM12345678AB9C")

        self.assertEqual(matches.count(), 2)

    @patch("scans.views._read_document", side_effect=RuntimeError("OCR failed"))
    def test_a_failed_scan_persists_with_no_fields(self, _read_document):
        response = self.client.post(
            URL,
            {
                "file": self._image(["ID No: CM12345678AB9C"], "front.png"),
                "document_type": "national_id",
            },
        )
        self.assertEqual(response.status_code, 500)

        scan = Scan.objects.get(pk=response.json()["scan_id"])

        self.assertEqual(scan.status, "failed")
        self.assertEqual(scan.fields.count(), 0)
        self.assertEqual(scan.readings.count(), 0)
