import re

from .base import competing_keywords, empty_field, extract_date, resolve_field

LICENSE_NUMBER_PATTERN = re.compile(r"\b[A-Z0-9]{6,16}\b")
LICENSE_CLASS_PATTERN = re.compile(r"\bCLASS[:\s]*([A-Z0-9]{1,3})\b", re.IGNORECASE)

FIELD_KEYWORDS = {
    "full_name": ["name", "surname", "full name"],
    "license_number": ["license no", "licence no", "dl no","dln", "license number"],
    "date_of_birth": ["date of birth", "dob", "d.o.b", "born"],
    "expiry_date": ["expiry", "expiration", "valid until", "exp date","exp","expires on"],
    "license_class": ["class", "category"],
    "sex": ["sex", "gender"],
    "address": ["address", "residence", ],
}


def parse(lines):
    """Extract driver's-license fields from a PaddleOCR line list."""
    fields = {
        "full_name": resolve_field(
            lines,
            FIELD_KEYWORDS["full_name"],
            exclude=competing_keywords(FIELD_KEYWORDS, "full_name"),
        ),
        "license_number": resolve_field(
            lines,
            FIELD_KEYWORDS["license_number"],
            fallback_pattern=LICENSE_NUMBER_PATTERN,
        ),
        "date_of_birth": resolve_field(
            lines,
            FIELD_KEYWORDS["date_of_birth"],
            exclude=competing_keywords(FIELD_KEYWORDS, "date_of_birth"),
        ),
        "expiry_date": resolve_field(
            lines,
            FIELD_KEYWORDS["expiry_date"],
            exclude=competing_keywords(FIELD_KEYWORDS, "expiry_date"),
        ),
        "license_class": resolve_field(
            lines,
            FIELD_KEYWORDS["license_class"],
            fallback_pattern=LICENSE_CLASS_PATTERN,
        ),
        "address": resolve_field(
            lines,
            FIELD_KEYWORDS["address"],
            exclude=competing_keywords(FIELD_KEYWORDS, "address"),
        ),
    }

    # Dates: if keyword matching missed either date, fall back to the
    # generic date scanner, preferring not to duplicate the same value.
    if fields["date_of_birth"]["value"] is None:
        fields["date_of_birth"] = extract_date(lines) or empty_field()
    if fields["expiry_date"]["value"] is None:
        candidate = extract_date(lines)
        if candidate and candidate["value"] != fields["date_of_birth"]["value"]:
            fields["expiry_date"] = candidate

    return fields
