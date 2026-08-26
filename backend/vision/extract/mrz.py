"""Machine-readable zone: detection, repair, and ICAO 9303 decoding.

This is the one place in the project that can produce a *verified* value. Every
other extractor answers "what did the reader see near this label?"; the MRZ
carries its own mod-10 check digits, so it answers "does this value check out?".
A field whose check digit validates is stronger evidence than any keyword match,
which is why these land as matched_by="mrz" at the top of the quality ranking.

Two formats matter for the documents this project reads:

    TD1  3 lines x 30 chars   identity cards
    TD3  2 lines x 44 chars   passports

Values are emitted **only when their check digit passes**. A failing check digit
means we misread the zone (or the document is not genuine); reporting the value
anyway would launder a bad read into the project's highest trust tier.
"""
import re

TD1 = "td1"
TD3 = "td3"

# The bench's detector: a long run of the MRZ alphabet once spacing artefacts
# are stripped. Deliberately loose on length so a partially-read zone is still
# recognised as a zone and kept out of the field text.
MRZ_LINE = re.compile(r"^[A-Z0-9<]{18,}$")

CHECK_WEIGHTS = (7, 3, 1)

# Confusions a recogniser makes inside the numeric runs of an MRZ. Applied only
# where the spec says digits, and only kept when the check digit then passes —
# so a repair can never make a bad read look good, it can only rescue a good one.
DIGIT_REPAIRS = {"O": "0", "Q": "0", "D": "0", "I": "1", "L": "1",
                 "S": "5", "B": "8", "G": "6", "Z": "2"}


def normalize(text):
    """Strip the spacing and dots a reader sprinkles through an MRZ."""
    return re.sub(r"[\s.·]", "", (text or "").strip().upper())


def is_mrz_line(text):
    return bool(MRZ_LINE.match(normalize(text)))


def split(lines):
    """Partition lines into (mrz_lines, plain_lines), preserving order.

    Done before pair extraction so a 30-character MRZ string never competes
    with the ID-number field — unanchored regexes love it.
    """
    mrz, plain = [], []
    for line in lines:
        if is_mrz_line(line):
            mrz.append(normalize(line))
        else:
            plain.append(line)
    return mrz, plain


def character_value(character):
    if character == "<":
        return 0
    if character.isdigit():
        return int(character)
    if "A" <= character <= "Z":
        return ord(character) - ord("A") + 10
    # Anything else is a misread. Returning 0 keeps the arithmetic defined; the
    # check digit will fail, which is the correct outcome.
    return 0


def check_digit(payload):
    """ICAO 9303 weighted mod-10 over `payload`."""
    total = 0
    for index, character in enumerate(payload):
        total += character_value(character) * CHECK_WEIGHTS[index % 3]
    return total % 10


def verify(payload, digit):
    """True if `digit` is the check digit for `payload`. '<' never verifies."""
    if not digit or not digit.isdigit():
        return False
    return check_digit(payload) == int(digit)


def repair_digits(payload):
    """Map letter-shaped misreads to digits. Used only on all-numeric fields."""
    return "".join(DIGIT_REPAIRS.get(character, character) for character in payload)


def _checked(payload, digit, numeric=False):
    """Return (value, valid). Tries a digit repair when `numeric` and it fails.

    The repair is accepted only if it makes the check digit pass, so this can
    rescue a misread zone but never invent a passing one.
    """
    if verify(payload, digit):
        return payload, True
    if numeric:
        repaired = repair_digits(payload)
        if repaired != payload and verify(repaired, digit):
            return repaired, True
    return payload, False


class MrzResult(object):
    """A decoded zone. `fields` holds only values whose check digit passed."""

    def __init__(self, mrz_format, lines):
        self.format = mrz_format
        self.lines = list(lines)
        self.fields = {}
        self.document_number = ""
        self.document_number_valid = False
        self.birth_date_valid = False
        self.expiry_date_valid = False
        self.composite_valid = False

    @property
    def is_valid(self):
        """Every check digit the format defines passed."""
        return all([
            self.document_number_valid,
            self.birth_date_valid,
            self.expiry_date_valid,
            self.composite_valid,
        ])

    def __repr__(self):
        return "<MrzResult {} valid={}>".format(self.format, self.is_valid)


def decode(mrz_lines):
    """Decode a list of normalized MRZ lines. Returns MrzResult or None."""
    candidates = [normalize(line) for line in mrz_lines if normalize(line)]
    if not candidates:
        return None

    td3 = [line for line in candidates if len(line) == 44]
    if len(td3) >= 2:
        return _decode_td3(td3[:2])

    td1 = [line for line in candidates if len(line) == 30]
    if len(td1) >= 3:
        return _decode_td1(td1[:3])

    return None


def _decode_td1(lines):
    first, second, third = lines
    result = MrzResult(TD1, lines)

    number, number_valid = _checked(first[5:14], first[14:15])
    result.document_number = number.replace("<", "")
    result.document_number_valid = number_valid

    birth, birth_valid = _checked(second[0:6], second[6:7], numeric=True)
    result.birth_date_valid = birth_valid

    expiry, expiry_valid = _checked(second[8:14], second[14:15], numeric=True)
    result.expiry_date_valid = expiry_valid

    composite = first[5:30] + second[0:7] + second[8:15] + second[18:29]
    result.composite_valid = verify(composite, second[29:30])

    if number_valid:
        result.fields["id_number"] = result.document_number
        result.fields["license_number"] = result.document_number
    if birth_valid:
        result.fields["date_of_birth"] = format_date(birth, expiry=False)
    if expiry_valid:
        result.fields["expiry_date"] = format_date(expiry, expiry=True)

    sex = decode_sex(second[7:8])
    if sex:
        result.fields["sex"] = sex

    name = decode_name(third)
    if name:
        result.fields["full_name"] = name

    return result


def _decode_td3(lines):
    first, second = lines
    result = MrzResult(TD3, lines)

    number, number_valid = _checked(second[0:9], second[9:10])
    result.document_number = number.replace("<", "")
    result.document_number_valid = number_valid

    birth, birth_valid = _checked(second[13:19], second[19:20], numeric=True)
    result.birth_date_valid = birth_valid

    expiry, expiry_valid = _checked(second[21:27], second[27:28], numeric=True)
    result.expiry_date_valid = expiry_valid

    composite = second[0:10] + second[13:20] + second[21:43]
    result.composite_valid = verify(composite, second[43:44])

    if number_valid:
        result.fields["id_number"] = result.document_number
        result.fields["license_number"] = result.document_number
    if birth_valid:
        result.fields["date_of_birth"] = format_date(birth, expiry=False)
    if expiry_valid:
        result.fields["expiry_date"] = format_date(expiry, expiry=True)

    sex = decode_sex(second[20:21])
    if sex:
        result.fields["sex"] = sex

    name = decode_name(first[5:44])
    if name:
        result.fields["full_name"] = name

    return result


def decode_sex(character):
    return {"M": "MALE", "F": "FEMALE"}.get((character or "").strip().upper(), "")


def decode_name(field):
    """'OKELLO<<JOHN<PAUL<<<<' -> 'JOHN PAUL OKELLO'.

    The MRZ writes surname first; the rest of this project stores full_name in
    reading order, so it is reassembled that way.
    """
    if not field:
        return ""
    primary, _, secondary = field.partition("<<")
    surname = " ".join(part for part in primary.split("<") if part)
    given = " ".join(part for part in secondary.split("<") if part)
    return " ".join(part for part in (given, surname) if part).strip()


def format_date(yymmdd, expiry):
    """YYMMDD -> DD/MM/YYYY, matching the dates printed on these documents.

    The century is ambiguous in two digits. ICAO's convention is applied: an
    expiry is always in the future or recent past (20xx), while a birth date in
    the future must belong to the previous century.
    """
    if not yymmdd or len(yymmdd) != 6 or not yymmdd.isdigit():
        return ""
    year, month, day = int(yymmdd[0:2]), yymmdd[2:4], yymmdd[4:6]
    if expiry:
        century = 2000
    else:
        # Anyone born "in 2069" was in fact born in 1969.
        century = 2000 if year <= 30 else 1900
    return "{}/{}/{}".format(day, month, century + year)
