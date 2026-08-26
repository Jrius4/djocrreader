"""Field assembly and the quality ranking.

This is where the module earns its keep. Four sources make claims about the
same field, and the ordering between them — mrz > label > keyword > pattern —
is the whole reason a vision read is worth more than a classical one.
"""
from django.test import SimpleTestCase

from scans.ocr.merge import QUALITY_RANK
from vision.extract import markdown
from vision.extract.fields import (
    LABEL,
    MRZ,
    extract_page,
    flag_disagreements,
    match_label,
    merge_sources,
    to_line_records,
)
from vision.extract import mrz as mrz_module
from scans.ocr.parsers.national_id import FIELD_KEYWORDS as ID_KEYWORDS

from .fixtures.responses import (
    DRIVERS_LICENSE_MARKDOWN,
    NATIONAL_ID_MARKDOWN,
    NATIONAL_ID_MISMATCH_MARKDOWN,
    STACKED_LABELS_MARKDOWN,
    TD1_LINES,
)


class LineRecordTests(SimpleTestCase):
    """The synthetic line list must satisfy the engine contract.

    The classical parsers read y-coordinates, so a VLM's coordinate-free output
    has to be given ordinal geometry before they will work at all. Mirrors the
    assertions in scans/tests/test_engines.py.
    """

    def test_records_honour_the_line_contract(self):
        records = to_line_records(["FIRST", "SECOND"], 0.9)

        for record in records:
            self.assertIsInstance(record["text"], str)
            self.assertTrue(0.0 <= record["confidence"] <= 1.0)
            self.assertEqual(len(record["bbox"]), 4)
            for point in record["bbox"]:
                self.assertEqual(len(point), 2)

    def test_records_sort_top_to_bottom(self):
        records = to_line_records(["A", "B", "C"], 0.9)
        ys = [sum(point[1] for point in r["bbox"]) / 4 for r in records]

        self.assertEqual(ys, sorted(ys))

    def test_consecutive_lines_stay_within_the_parsers_search_gap(self):
        """find_lines_below() uses max_y_gap=60; a wider step breaks it."""
        records = to_line_records(["LABEL", "value"], 0.9)
        first = sum(point[1] for point in records[0]["bbox"]) / 4
        second = sum(point[1] for point in records[1]["bbox"]) / 4

        self.assertLess(second - first, 60)


class MatchLabelTests(SimpleTestCase):
    KEYWORDS = {
        "date_of_birth": ["date of birth", "dob"],
        "id_number": ["id no", "id number"],
    }

    def test_an_exact_label_matches_its_field(self):
        self.assertEqual(match_label("ID No", self.KEYWORDS), "id_number")

    def test_a_trailing_colon_is_ignored(self):
        self.assertEqual(
            match_label("Date of Birth:", self.KEYWORDS), "date_of_birth"
        )

    def test_the_longer_keyword_wins(self):
        """'dob' is a substring of nothing useful; 'date of birth' is specific."""
        self.assertEqual(
            match_label("Date of Birth", self.KEYWORDS), "date_of_birth"
        )

    def test_an_ocr_misread_still_matches_fuzzily(self):
        self.assertEqual(
            match_label("Dato of Birth", self.KEYWORDS), "date_of_birth"
        )

    def test_an_unrelated_label_matches_nothing(self):
        self.assertIsNone(match_label("Issuing Authority", self.KEYWORDS))

    def test_place_of_birth_is_not_stolen_by_date_of_birth(self):
        """The collision base.py documents: the two score 0.82 against each other.

        An exact match anywhere beats every fuzzy one, and "place of birth" is
        an exact keyword for `address`, so the exact pass claims it first.
        """
        self.assertEqual(
            match_label("Place of Birth", ID_KEYWORDS), "address"
        )
        self.assertEqual(
            match_label("Date of Birth", ID_KEYWORDS), "date_of_birth"
        )


class PrecedenceTests(SimpleTestCase):
    def test_the_ranking_orders_verified_above_guessed(self):
        self.assertGreater(QUALITY_RANK[MRZ], QUALITY_RANK[LABEL])
        self.assertGreater(QUALITY_RANK[LABEL], QUALITY_RANK["keyword"])
        self.assertGreater(QUALITY_RANK["keyword"], QUALITY_RANK["pattern"])

    def test_a_verified_mrz_value_beats_a_confident_pattern_guess(self):
        merged = merge_sources(
            {"id_number": {"value": "D23145890", "confidence": 1.0, "matched_by": MRZ}},
            {"id_number": {"value": "REPUBLIC", "confidence": 0.99,
                           "matched_by": "pattern"}},
        )

        self.assertEqual(merged["id_number"]["value"], "D23145890")

    def test_an_empty_claim_never_displaces_a_real_one(self):
        merged = merge_sources(
            {"sex": {"value": "MALE", "confidence": 0.9, "matched_by": LABEL}},
            {"sex": {"value": None, "confidence": 0.0, "matched_by": None}},
        )

        self.assertEqual(merged["sex"]["value"], "MALE")

    def test_equal_quality_keeps_the_earlier_source(self):
        merged = merge_sources(
            {"sex": {"value": "FIRST", "confidence": 0.8, "matched_by": LABEL}},
            {"sex": {"value": "SECOND", "confidence": 0.8, "matched_by": LABEL}},
        )

        self.assertEqual(merged["sex"]["value"], "FIRST")


class ExtractPageTests(SimpleTestCase):
    def test_a_national_id_reads_its_fields_from_labels_and_the_mrz(self):
        lines = markdown.to_lines(NATIONAL_ID_MARKDOWN)

        fields, mrz_result, _records = extract_page(lines, "national_id", 0.9)

        self.assertTrue(mrz_result.is_valid)
        # The MRZ outranks the printed name and date.
        self.assertEqual(fields["full_name"]["matched_by"], MRZ)
        self.assertEqual(fields["full_name"]["value"], "ANNA MARIA ERIKSSON")
        self.assertEqual(fields["date_of_birth"]["value"], "12/08/1974")
        # Date of issue is not in any MRZ, so it comes from the printed label.
        self.assertEqual(fields["date_of_issue"]["value"], "03/01/2019")
        self.assertEqual(fields["date_of_issue"]["matched_by"], LABEL)

    def test_the_mrz_is_kept_out_of_the_parsed_line_text(self):
        """Otherwise the id_number regex fallback matches the zone itself."""
        lines = markdown.to_lines(NATIONAL_ID_MARKDOWN)

        _fields, _mrz, records = extract_page(lines, "national_id", 0.9)

        text = " ".join(record["text"] for record in records)
        self.assertNotIn(TD1_LINES[0], text)

    def test_a_licence_without_a_zone_still_reads_its_labels(self):
        lines = markdown.to_lines(DRIVERS_LICENSE_MARKDOWN)

        fields, mrz_result, _records = extract_page(lines, "drivers_license", 0.9)

        self.assertIsNone(mrz_result)
        self.assertEqual(fields["license_number"]["value"], "DL0099887")
        self.assertEqual(fields["license_number"]["matched_by"], LABEL)
        self.assertEqual(fields["expiry_date"]["value"], "14/06/2029")
        self.assertEqual(fields["address"]["value"], "P.O. Box 4471, Nairobi")

    def test_stacked_labels_fall_through_to_the_keyword_parsers(self):
        """pairs.py declines these; extract_field_by_keyword resolves them."""
        lines = markdown.to_lines(STACKED_LABELS_MARKDOWN)

        fields, _mrz, _records = extract_page(lines, "national_id", 0.9)

        self.assertEqual(fields["full_name"]["value"], "NAKATO")
        self.assertEqual(fields["full_name"]["matched_by"], "keyword")
        self.assertEqual(fields["date_of_birth"]["value"], "07/02/1995")

    def test_every_expected_field_is_present_even_when_not_found(self):
        lines = markdown.to_lines(STACKED_LABELS_MARKDOWN)

        fields, _mrz, _records = extract_page(lines, "national_id", 0.9)

        self.assertIn("address", fields)
        self.assertIsNone(fields["address"]["value"])

    def test_an_unknown_document_type_parses_nothing_rather_than_raising(self):
        fields, _mrz, _records = extract_page(["Surname: X"], "passport", 0.9)

        self.assertEqual(fields, {})


class DisagreementTests(SimpleTestCase):
    def test_a_printed_value_contradicting_the_zone_is_flagged(self):
        lines = markdown.to_lines(NATIONAL_ID_MISMATCH_MARKDOWN)
        _mrz_lines, plain = mrz_module.split(lines)
        result = mrz_module.decode(_mrz_lines)

        fields = {
            "id_number": {"value": "CM90099999ZZZZ", "confidence": 0.9,
                          "matched_by": LABEL},
        }
        flag_disagreements(fields, result)

        self.assertTrue(fields["id_number"]["disagrees_with_mrz"])

    def test_an_agreeing_value_is_not_flagged(self):
        result = mrz_module.decode(TD1_LINES)
        fields = {
            "id_number": {"value": "D23145890", "confidence": 0.9,
                          "matched_by": LABEL},
        }
        flag_disagreements(fields, result)

        self.assertNotIn("disagrees_with_mrz", fields["id_number"])

    def test_formatting_differences_are_not_disagreements(self):
        """'D23 145 890' and 'D23145890' are the same number."""
        result = mrz_module.decode(TD1_LINES)
        fields = {
            "id_number": {"value": "D23 145 890", "confidence": 0.9,
                          "matched_by": LABEL},
        }
        flag_disagreements(fields, result)

        self.assertNotIn("disagrees_with_mrz", fields["id_number"])

    def test_a_field_the_mrz_itself_supplied_cannot_disagree(self):
        result = mrz_module.decode(TD1_LINES)
        fields = {
            "id_number": {"value": "D23145890", "confidence": 1.0,
                          "matched_by": MRZ},
        }
        flag_disagreements(fields, result)

        self.assertNotIn("disagrees_with_mrz", fields["id_number"])

    def test_a_document_with_no_zone_flags_nothing(self):
        fields = {"id_number": {"value": "X", "confidence": 0.9,
                                "matched_by": LABEL}}

        self.assertEqual(flag_disagreements(fields, None), fields)
