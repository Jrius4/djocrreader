"""Label/value picking.

Ported from the source package's browser bench, which is where the heuristics
were validated. The tests that matter most are the ones pinning what this layer
deliberately *declines* to do: an over-eager pair is promoted to `label`
quality and would outrank the keyword parser's correct answer, so declining is
the safe failure.
"""
from django.test import SimpleTestCase

from vision.extract import markdown
from vision.extract.pairs import extract, looks_like_label

from .fixtures.responses import NATIONAL_ID_MARKDOWN, STACKED_LABELS_MARKDOWN


class InlinePairTests(SimpleTestCase):
    def test_a_colon_separates_label_from_value(self):
        pairs, loose = extract(["Surname: OKELLO"])

        self.assertEqual(pairs, [("Surname", "OKELLO")])
        self.assertEqual(loose, [])

    def test_a_value_containing_colons_is_kept_whole(self):
        pairs, _ = extract(["Address: Plot 4: Kampala"])

        self.assertEqual(pairs, [("Address", "Plot 4: Kampala")])

    def test_a_label_with_an_empty_value_takes_the_next_line(self):
        pairs, loose = extract(["Address:", "Plot 12, Kampala"])

        self.assertEqual(pairs, [("Address", "Plot 12, Kampala")])
        self.assertEqual(loose, [])

    def test_a_dangling_label_with_nothing_after_it_stays_loose(self):
        pairs, loose = extract(["Address:"])

        self.assertEqual(pairs, [])
        self.assertEqual(loose, ["Address:"])

    def test_the_national_id_fixture_yields_its_printed_fields(self):
        pairs, _ = extract(markdown.to_lines(NATIONAL_ID_MARKDOWN))

        self.assertIn(("ID No", "CM90012345ABCD"), pairs)
        self.assertIn(("Date of Birth", "12/08/1974"), pairs)
        self.assertIn(("Surname", "OKELLO"), pairs)


class TwoLinePairTests(SimpleTestCase):
    def test_a_label_line_pairs_with_the_value_below_it(self):
        pairs, _ = extract(["ADDRESS", "Plot 12, Kampala"])

        self.assertEqual(pairs, [("ADDRESS", "Plot 12, Kampala")])

    def test_a_run_of_uppercase_values_is_declined_rather_than_guessed(self):
        """SURNAME / NAKATO / GIVEN NAMES / SARAH is ambiguous in text alone.

        Nothing distinguishes label from value here, so this layer refuses and
        leaves every line loose. extract_field_by_keyword() resolves it using
        each field's competing keywords — see test_fields.py.
        """
        pairs, loose = extract(markdown.to_lines(STACKED_LABELS_MARKDOWN))

        self.assertNotIn(("SURNAME", "NAKATO"), pairs)
        self.assertIn("NAKATO", loose)
        self.assertIn("SURNAME", loose)

    def test_a_label_at_the_very_end_has_no_value_to_take(self):
        pairs, loose = extract(["SOMETHING", "a value", "DANGLING"])

        self.assertEqual(pairs, [("SOMETHING", "a value")])
        self.assertEqual(loose, ["DANGLING"])


class LooksLikeLabelTests(SimpleTestCase):
    def test_uppercase_text_is_a_candidate_label(self):
        self.assertTrue(looks_like_label("DATE OF BIRTH"))

    def test_a_date_is_not_a_label_despite_having_no_lowercase(self):
        self.assertFalse(looks_like_label("14/03/1990"))

    def test_a_long_line_is_prose_not_a_label(self):
        self.assertFalse(looks_like_label("A" * 60))

    def test_mixed_case_is_not_a_label_line(self):
        self.assertFalse(looks_like_label("Date of Birth"))
