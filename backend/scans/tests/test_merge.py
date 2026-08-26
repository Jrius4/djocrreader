from django.test import SimpleTestCase

from scans.ocr.merge import (
    combine_raw_text,
    merge_field_candidates,
    overall_confidence,
)


def field(value, confidence=0.9, matched_by="keyword"):
    return {"value": value, "confidence": confidence, "matched_by": matched_by}


def empty():
    return {"value": None, "confidence": 0.0, "matched_by": None}


class MergeFieldCandidatesTests(SimpleTestCase):
    def test_back_fills_a_field_the_front_missed(self):
        merged = merge_field_candidates([
            ("front", {"full_name": field("JANE"), "address": empty()}),
            ("back", {"full_name": empty(), "address": field("12 KAMPALA RD")}),
        ])

        self.assertEqual(merged["full_name"]["value"], "JANE")
        self.assertEqual(merged["full_name"]["side"], "front")
        self.assertEqual(merged["address"]["value"], "12 KAMPALA RD")
        self.assertEqual(merged["address"]["side"], "back")

    def test_labelled_match_beats_a_more_confident_guess(self):
        """Quality outranks confidence — this is the whole point of the merge.

        A pattern hit is an unanchored regex that can match any 6-16 char
        token, so a lower-confidence labelled value is the safer answer.
        """
        merged = merge_field_candidates([
            ("front", {"id_number": field("REPUBLIC", 0.99, "pattern")}),
            ("back", {"id_number": field("CM12345678", 0.71, "keyword")}),
        ])

        self.assertEqual(merged["id_number"]["value"], "CM12345678")
        self.assertEqual(merged["id_number"]["side"], "back")

    def test_higher_confidence_wins_within_the_same_quality(self):
        merged = merge_field_candidates([
            ("front", {"sex": field("F", 0.60)}),
            ("back", {"sex": field("FEMALE", 0.95)}),
        ])

        self.assertEqual(merged["sex"]["value"], "FEMALE")

    def test_front_wins_ties(self):
        merged = merge_field_candidates([
            ("front", {"full_name": field("JANE MUKASA", 0.9)}),
            ("back", {"full_name": field("J MUKASA", 0.9)}),
        ])

        self.assertEqual(merged["full_name"]["value"], "JANE MUKASA")
        self.assertEqual(merged["full_name"]["side"], "front")

    def test_field_found_on_neither_side_is_still_present_with_no_side(self):
        merged = merge_field_candidates([
            ("front", {"address": empty()}),
            ("back", {"address": empty()}),
        ])

        self.assertIn("address", merged)
        self.assertIsNone(merged["address"]["value"])
        self.assertIsNone(merged["address"]["side"])

    def test_single_side_is_unchanged_apart_from_the_side_tag(self):
        merged = merge_field_candidates([
            ("front", {"full_name": field("JANE"), "address": empty()}),
        ])

        self.assertEqual(merged["full_name"]["value"], "JANE")
        self.assertEqual(merged["full_name"]["confidence"], 0.9)
        self.assertEqual(merged["full_name"]["matched_by"], "keyword")
        self.assertEqual(merged["full_name"]["side"], "front")


class RawTextTests(SimpleTestCase):
    def test_single_section_is_not_labelled(self):
        self.assertEqual(combine_raw_text([("Front", "HELLO")]), "HELLO")

    def test_multiple_sections_are_labelled(self):
        combined = combine_raw_text([("Front", "HELLO"), ("Back", "WORLD")])

        self.assertIn("--- Front ---", combined)
        self.assertIn("--- Back ---", combined)
        self.assertLess(combined.index("HELLO"), combined.index("WORLD"))

    def test_blank_sections_are_dropped(self):
        self.assertEqual(combine_raw_text([("Front", "HELLO"), ("Back", "   ")]), "HELLO")


class OverallConfidenceTests(SimpleTestCase):
    """The score has to reflect coverage and match quality, not just OCR.

    Every case below is anchored on a real reading that is already in the
    database, because the synthetic fixtures scored 94% while real documents
    failed completely.
    """

    def test_a_clean_full_read_scores_high(self):
        """Six of six, every value read from its own label."""
        fields = {f"f{i}": field("X", 0.94) for i in range(6)}

        self.assertAlmostEqual(overall_confidence(fields), 0.94)

    def test_missing_fields_drag_the_score_down(self):
        """Coverage counts: finding half the fields cannot score full marks."""
        fields = {"a": field("X", 0.9), "b": field("Y", 0.9), "c": empty()}

        # Two clean hits out of three expected fields.
        self.assertAlmostEqual(overall_confidence(fields), 0.6)

    def test_real_ugandan_id_no_longer_reports_high_confidence(self):
        """Scan #24: three pattern guesses, nothing correct, previously 0.86.

        id_number came back as the word "REPUBLIC" at 0.96 OCR confidence
        while full_name, date_of_issue and address were never found.
        """
        fields = {
            "id_number": field("REPUBLIC", 0.96, "pattern"),
            "date_of_birth": field("00.00.0000", 0.85, "pattern"),
            "sex": field("F", 0.76, "pattern"),
            "full_name": empty(),
            "date_of_issue": empty(),
            "address": empty(),
        }

        score = overall_confidence(fields)

        self.assertLess(score, 0.6, "must fall below the success threshold")
        self.assertLess(score, 0.25)

    def test_real_kenyan_licence_no_longer_reports_high_confidence(self):
        """Scan #14: expiry_date held the date of birth. 0 of 6 correct."""
        fields = {
            "license_number": field("4%, |", 0.42, "keyword"),
            "date_of_birth": field("\u201c Machakos.", 0.45, "keyword"),
            "expiry_date": field("19.02.1987", 0.40, "pattern"),
            "full_name": empty(),
            "license_class": empty(),
            "address": empty(),
        }

        self.assertLess(overall_confidence(fields), 0.6)

    def test_a_confident_guess_scores_below_a_less_confident_label(self):
        """The core inversion the old scoring got wrong."""
        guessed = {"id_number": field("REPUBLIC", 0.96, "pattern")}
        labelled = {"id_number": field("CM12345678", 0.70, "keyword")}

        self.assertLess(overall_confidence(guessed), overall_confidence(labelled))

    def test_zero_when_nothing_was_found(self):
        self.assertEqual(overall_confidence({"a": empty()}), 0.0)

    def test_zero_for_an_empty_result(self):
        self.assertEqual(overall_confidence({}), 0.0)
