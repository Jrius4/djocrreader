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
    def test_averages_only_fields_that_found_a_value(self):
        result = overall_confidence({
            "a": field("X", 0.8), "b": field("Y", 1.0), "c": empty(),
        })

        self.assertAlmostEqual(result, 0.9)

    def test_zero_when_nothing_was_found(self):
        self.assertEqual(overall_confidence({"a": empty()}), 0.0)
