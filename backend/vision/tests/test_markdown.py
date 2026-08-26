"""Markdown normalization.

The model returns a page as markdown, and every rule here exists because some
piece of that decoration breaks the picking layer downstream. The one worth
naming: "**Surname:** OKELLO" does not match the label/value regex until the
emphasis is gone, so without this step the strongest extraction path silently
never fires.
"""
from django.test import SimpleTestCase

from vision.extract import markdown

from .fixtures.responses import (
    DRIVERS_LICENSE_MARKDOWN,
    EMPTY_FENCE_MARKDOWN,
    NATIONAL_ID_MARKDOWN,
)


class ToLinesTests(SimpleTestCase):
    def test_fences_are_dropped_but_their_contents_survive(self):
        lines = markdown.to_lines(NATIONAL_ID_MARKDOWN)

        self.assertNotIn("```markdown", lines)
        self.assertIn("Surname: OKELLO", lines)

    def test_headings_lose_their_hashes(self):
        self.assertEqual(
            markdown.to_lines("# REPUBLIC OF UGANDA"), ["REPUBLIC OF UGANDA"]
        )

    def test_emphasis_is_stripped_so_labels_can_match(self):
        self.assertEqual(
            markdown.to_lines("**ID No:** CM123"), ["ID No: CM123"]
        )

    def test_a_table_row_becomes_one_line_per_cell(self):
        lines = markdown.to_lines(DRIVERS_LICENSE_MARKDOWN)

        # Two fields sharing a row are two fields, not one string.
        self.assertIn("License No: DL0099887", lines)
        self.assertIn("Expiry Date: 14/06/2029", lines)

    def test_table_separator_rows_carry_no_content(self):
        self.assertEqual(markdown.to_lines("| --- | :---: |"), [])

    def test_bullets_and_links_are_unwrapped(self):
        self.assertEqual(
            markdown.to_lines("- [Address](x): Kampala"), ["Address: Kampala"]
        )

    def test_an_empty_fence_yields_nothing(self):
        """The signature of a wrong prompt. It must not look like a read."""
        self.assertEqual(markdown.to_lines(EMPTY_FENCE_MARKDOWN), [])

    def test_blank_lines_are_dropped_and_order_is_preserved(self):
        self.assertEqual(
            markdown.to_lines("FIRST\n\n\nSECOND\n   \nTHIRD"),
            ["FIRST", "SECOND", "THIRD"],
        )
