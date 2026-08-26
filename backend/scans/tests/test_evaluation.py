from django.test import SimpleTestCase

from scans.evaluation import (
    CORRECT_ABSENT,
    EXACT,
    MISSED,
    NORMALIZED,
    SPURIOUS,
    WRONG,
    compare,
    normalize_date,
    summarize,
)


class CompareTests(SimpleTestCase):
    def test_identical_values_are_exact(self):
        self.assertEqual(compare("full_name", "JANE MUKASA", "JANE MUKASA"), EXACT)

    def test_case_and_spacing_differences_are_normalized(self):
        self.assertEqual(compare("full_name", "jane  mukasa", "JANE MUKASA"), NORMALIZED)

    def test_date_separators_are_normalized(self):
        """19.02.1987 and 19/02/1987 are the same date on these documents."""
        self.assertEqual(compare("date_of_birth", "19.02.1987", "19/02/1987"), NORMALIZED)
        self.assertEqual(compare("date_of_birth", "1987-02-19", "19.02.1987"), NORMALIZED)

    def test_a_different_date_is_wrong_not_normalized(self):
        """The real Kenyan licence returned the DOB in the expiry field."""
        self.assertEqual(compare("expiry_date", "19.02.1987", "23.03.2017"), WRONG)

    def test_licence_class_prefix_is_ignored(self):
        """A pattern hit keeps the literal word: "CLASS B" vs "B"."""
        self.assertEqual(compare("license_class", "CLASS B", "B"), NORMALIZED)

    def test_finding_nothing_when_there_is_something_is_missed(self):
        self.assertEqual(compare("full_name", None, "RACHEL DAVIS"), MISSED)

    def test_finding_nothing_when_there_is_nothing_is_correct(self):
        self.assertEqual(compare("address", None, ""), CORRECT_ABSENT)

    def test_inventing_a_value_is_spurious_not_wrong(self):
        """The dangerous case: a field read that is not on the document.

        Kept distinct from `wrong` because it looks like a successful read.
        """
        self.assertEqual(compare("address", "12 KAMPALA ROAD", ""), SPURIOUS)

    def test_the_republic_failure_is_wrong(self):
        self.assertEqual(compare("id_number", "REPUBLIC", "AA00000000AA0A"), WRONG)


class NormalizeDateTests(SimpleTestCase):
    def test_parses_day_first_formats(self):
        for text in ["19.02.1987", "19/02/1987", "19-02-1987"]:
            self.assertEqual(normalize_date(text), "1987-02-19", text)

    def test_parses_iso(self):
        self.assertEqual(normalize_date("1987-02-19"), "1987-02-19")

    def test_rejects_non_dates(self):
        for text in ["REPUBLIC", "", None, "12 KAMPALA ROAD", "00.00.0000"]:
            self.assertIsNone(normalize_date(text), text)


class SummarizeTests(SimpleTestCase):
    def test_counts_and_accuracy_per_field_and_overall(self):
        report = summarize([
            ("id_number", EXACT),
            ("id_number", WRONG),
            ("address", CORRECT_ABSENT),
        ])

        self.assertEqual(report["id_number"]["n"], 2)
        self.assertAlmostEqual(report["id_number"]["accuracy"], 0.5)
        # A correct absence counts as correct.
        self.assertAlmostEqual(report["address"]["accuracy"], 1.0)
        self.assertEqual(report["__all__"]["n"], 3)
        self.assertAlmostEqual(report["__all__"]["accuracy"], 2 / 3)

    def test_empty_input_does_not_divide_by_zero(self):
        self.assertEqual(summarize([])["__all__"]["accuracy"], 0.0)
