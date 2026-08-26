from django.test import SimpleTestCase

from scans.ocr.parsers import (
    UnsupportedDocumentTypeError,
    drivers_license,
    national_id,
    parse_fields,
)

from .fixtures.sample_lines import (
    DRIVERS_LICENSE_LINES,
    NATIONAL_ID_LINES,
    NOISY_LABEL_LINES,
)


class NationalIdParserTests(SimpleTestCase):
    def test_extracts_all_expected_fields(self):
        fields = national_id.parse(NATIONAL_ID_LINES)

        self.assertEqual(fields["full_name"]["value"], "JANE MUKASA")
        self.assertEqual(fields["id_number"]["value"], "CM12345678AB9C")
        self.assertEqual(fields["date_of_birth"]["value"], "12/05/1990")
        self.assertEqual(fields["sex"]["value"], "F")
        self.assertEqual(fields["date_of_issue"]["value"], "01/01/2020")
        self.assertIn("Plot 4 Freedom Ave", fields["address"]["value"])

    def test_missing_field_returns_empty_placeholder(self):
        fields = national_id.parse([])

        for field in fields.values():
            self.assertIsNone(field["value"])
            self.assertEqual(field["confidence"], 0.0)
            self.assertIsNone(field["matched_by"])


class DriversLicenseParserTests(SimpleTestCase):
    def test_extracts_all_expected_fields(self):
        fields = drivers_license.parse(DRIVERS_LICENSE_LINES)

        self.assertEqual(fields["full_name"]["value"], "JOHN DOE")
        self.assertEqual(fields["license_number"]["value"], "DL987654321")
        self.assertEqual(fields["date_of_birth"]["value"], "03/11/1985")
        self.assertEqual(fields["expiry_date"]["value"], "03/11/2029")
        self.assertEqual(fields["license_class"]["value"], "B")


class FuzzyKeywordMatchingTests(SimpleTestCase):
    def test_tolerates_ocr_label_misread(self):
        fields = national_id.parse(NOISY_LABEL_LINES)

        # "Date cf Birth" (OCR misread of "Date of Birth") should still match.
        self.assertEqual(fields["date_of_birth"]["value"], "07/07/1999")


class ParserDispatchTests(SimpleTestCase):
    def test_unknown_document_type_is_not_silently_ignored(self):
        with self.assertRaisesRegex(UnsupportedDocumentTypeError, "passport"):
            parse_fields("passport", [])
