"""MRZ decoding.

The specimens are ICAO 9303's own reference examples, whose check digits are
known-good. That matters: a decoder tested against an MRZ this project
generated would only prove it agrees with itself.

The load-bearing behaviour is the refusal. Every value here is emitted only if
its check digit passes, because `mrz` is the top of the quality ranking — a
value that reaches it on a failed check has laundered a bad read into the most
trusted tier in the project.
"""
from django.test import SimpleTestCase

from vision.extract import mrz

from .fixtures.responses import TD1_LINES, TD3_LINES


class CheckDigitTests(SimpleTestCase):
    def test_the_icao_worked_example(self):
        """ICAO 9303's own worked example: D23145890734 -> 9.

        Weights cycle 7,3,1 and letters count as position+10, so this is
        91+6+3+7+12+5+56+27+0+49+9+4 = 269, and 269 mod 10 = 9.
        """
        self.assertEqual(mrz.check_digit("D23145890734"), 9)

    def test_filler_characters_count_as_zero(self):
        self.assertEqual(mrz.check_digit("<<<"), 0)

    def test_letters_carry_their_alphabet_position_plus_ten(self):
        self.assertEqual(mrz.character_value("A"), 10)
        self.assertEqual(mrz.character_value("Z"), 35)
        self.assertEqual(mrz.character_value("<"), 0)
        self.assertEqual(mrz.character_value("7"), 7)

    def test_a_filler_is_never_a_valid_check_digit(self):
        self.assertFalse(mrz.verify("ABC", "<"))


class DetectionTests(SimpleTestCase):
    def test_an_mrz_line_is_recognised(self):
        self.assertTrue(mrz.is_mrz_line(TD1_LINES[0]))

    def test_ordinary_text_is_not(self):
        self.assertFalse(mrz.is_mrz_line("Date of Birth: 12/08/1974"))
        self.assertFalse(mrz.is_mrz_line("REPUBLIC OF UGANDA"))

    def test_spacing_artefacts_are_normalized_away(self):
        spaced = "I<UTO D23145890 7<<<<<<<<<<<<<<<"

        self.assertTrue(mrz.is_mrz_line(spaced))

    def test_split_keeps_the_zone_out_of_the_field_text(self):
        """An unanchored [A-Z0-9]{6,16} loves a 30-character MRZ string."""
        mrz_lines, plain = mrz.split(["ID No: CM123"] + TD1_LINES)

        self.assertEqual(len(mrz_lines), 3)
        self.assertEqual(plain, ["ID No: CM123"])


class Td1Tests(SimpleTestCase):
    def setUp(self):
        self.result = mrz.decode(TD1_LINES)

    def test_the_reference_specimen_fully_validates(self):
        self.assertEqual(self.result.format, mrz.TD1)
        self.assertTrue(self.result.is_valid)

    def test_it_yields_the_documents_fields(self):
        self.assertEqual(self.result.document_number, "D23145890")
        self.assertEqual(self.result.fields["date_of_birth"], "12/08/1974")
        self.assertEqual(self.result.fields["expiry_date"], "15/04/2012")
        self.assertEqual(self.result.fields["sex"], "FEMALE")

    def test_the_name_is_reassembled_in_reading_order(self):
        """The zone writes the surname first; the rest of the app does not."""
        self.assertEqual(self.result.fields["full_name"], "ANNA MARIA ERIKSSON")


class Td3Tests(SimpleTestCase):
    def setUp(self):
        self.result = mrz.decode(TD3_LINES)

    def test_the_reference_specimen_fully_validates(self):
        self.assertEqual(self.result.format, mrz.TD3)
        self.assertTrue(self.result.is_valid)

    def test_it_yields_the_documents_fields(self):
        self.assertEqual(self.result.document_number, "L898902C3")
        self.assertEqual(self.result.fields["date_of_birth"], "12/08/1974")
        self.assertEqual(self.result.fields["full_name"], "ANNA MARIA ERIKSSON")


class RefusalTests(SimpleTestCase):
    """Each check digit, broken on its own, must suppress its own value."""

    def test_a_broken_document_number_check_suppresses_the_number(self):
        broken = list(TD1_LINES)
        broken[0] = broken[0][:14] + "0" + broken[0][15:]

        result = mrz.decode(broken)

        self.assertFalse(result.document_number_valid)
        self.assertNotIn("id_number", result.fields)
        # A different field's check digit is unaffected.
        self.assertTrue(result.birth_date_valid)

    def test_a_broken_birth_date_check_suppresses_the_date(self):
        broken = list(TD1_LINES)
        broken[1] = broken[1][:6] + "9" + broken[1][7:]

        result = mrz.decode(broken)

        self.assertFalse(result.birth_date_valid)
        self.assertNotIn("date_of_birth", result.fields)

    def test_a_broken_expiry_check_suppresses_the_expiry(self):
        broken = list(TD1_LINES)
        broken[1] = broken[1][:14] + "0" + broken[1][15:]

        result = mrz.decode(broken)

        self.assertFalse(result.expiry_date_valid)
        self.assertNotIn("expiry_date", result.fields)

    def test_a_broken_composite_leaves_the_zone_unverified(self):
        broken = list(TD1_LINES)
        broken[1] = broken[1][:29] + "0"

        result = mrz.decode(broken)

        self.assertFalse(result.composite_valid)
        self.assertFalse(result.is_valid)

    def test_the_wrong_number_of_lines_decodes_to_nothing(self):
        self.assertIsNone(mrz.decode(TD1_LINES[:2]))
        self.assertIsNone(mrz.decode([]))

    def test_a_document_with_no_zone_produces_no_record(self):
        self.assertIsNone(mrz.decode(["REPUBLIC OF UGANDA", "Surname: OKELLO"]))


class RepairTests(SimpleTestCase):
    def test_a_letter_shaped_digit_is_repaired_when_the_check_then_passes(self):
        """A recogniser reading 740812 as 74O812 should not lose the date."""
        misread = list(TD1_LINES)
        misread[1] = "74O8122F1204159UTO<<<<<<<<<<<6"

        result = mrz.decode(misread)

        self.assertTrue(result.birth_date_valid)
        self.assertEqual(result.fields["date_of_birth"], "12/08/1974")

    def test_a_repair_that_does_not_validate_is_not_kept(self):
        """The repair can rescue a good read; it can never manufacture one."""
        misread = list(TD1_LINES)
        misread[1] = "99O8122F1204159UTO<<<<<<<<<<<6"

        result = mrz.decode(misread)

        self.assertFalse(result.birth_date_valid)
        self.assertNotIn("date_of_birth", result.fields)


class DateFormattingTests(SimpleTestCase):
    def test_an_expiry_is_always_this_century(self):
        self.assertEqual(mrz.format_date("290614", expiry=True), "14/06/2029")

    def test_a_two_digit_birth_year_past_the_window_is_last_century(self):
        self.assertEqual(mrz.format_date("880614", expiry=False), "14/06/1988")

    def test_a_recent_birth_year_stays_this_century(self):
        self.assertEqual(mrz.format_date("050614", expiry=False), "14/06/2005")

    def test_a_malformed_date_yields_nothing_rather_than_a_guess(self):
        self.assertEqual(mrz.format_date("74O812", expiry=False), "")
        self.assertEqual(mrz.format_date("", expiry=False), "")


class NameTests(SimpleTestCase):
    def test_a_surname_only_zone_still_yields_a_name(self):
        self.assertEqual(mrz.decode_name("OKELLO<<<<<<"), "OKELLO")

    def test_multiple_given_names_are_joined(self):
        self.assertEqual(
            mrz.decode_name("OKELLO<<JOHN<PAUL<<<<"), "JOHN PAUL OKELLO"
        )

    def test_an_empty_field_yields_nothing(self):
        self.assertEqual(mrz.decode_name(""), "")
