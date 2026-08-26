from django.test import SimpleTestCase

from scans.ocr.parsers.base import value_after_keyword_prefix

from scans.ocr.parsers import drivers_license, national_id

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


class KeywordPrefixTests(SimpleTestCase):
    """value_after_keyword_prefix must not match inside a longer word."""

    EXPIRY = ["expiry", "expiration", "valid until", "exp date", "exp", "expires on"]

    def test_a_short_keyword_inside_a_longer_word_is_ignored(self):
        """"exp" sits inside "EXPIRY"; returning "IRY" as a date is nonsense.

        Seen for real on a Kenyan licence read by PaddleOCR, whose labels are
        legible enough for this to fire where Tesseract's garbled text hid it.
        """
        self.assertIsNone(value_after_keyword_prefix("DATE OF EXPIRY", self.EXPIRY))

    def test_a_genuine_value_after_the_label_is_still_returned(self):
        self.assertEqual(
            value_after_keyword_prefix("Expiry: 30/09/2028", self.EXPIRY), "30/09/2028"
        )

    def test_a_dropped_separator_is_still_handled(self):
        """The reason this function exists — OCR eating the ':' glyph."""
        self.assertEqual(
            value_after_keyword_prefix("ID NoCM12345678AB9C", ["id no", "id number"]),
            "CM12345678AB9C",
        )

    def test_the_longest_matching_keyword_wins(self):
        self.assertEqual(
            value_after_keyword_prefix("exp date 01/01/2030", self.EXPIRY),
            "01/01/2030",
        )
