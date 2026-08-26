import re

from .base import competing_keywords, empty_field, resolve_field

ID_NUMBER_PATTERN = re.compile(r"\b[A-Z0-9]{6,16}\b")
SEX_PATTERN = re.compile(r"\b(MALE|FEMALE|[MF])\b", re.IGNORECASE)

FIELD_KEYWORDS = {
    "full_name": ["name", "surname", "full name"],
    "id_number": ["id no", "id number", "card no", "passport card no."],
    "date_of_birth": ["date of birth", "dob", "d.o.b", "born"],
    "sex": ["sex", "gender"],
    "date_of_issue": ["date of issue", "issued", "issue date","issued on"],
    "address": ["address", "residence", "place of birth"],
}


def parse(lines):
    """Extract national-ID fields from a PaddleOCR line list."""
    fields = {
        "full_name": resolve_field(
            lines,
            FIELD_KEYWORDS["full_name"],
            exclude=competing_keywords(FIELD_KEYWORDS, "full_name"),
        ),
        "id_number": resolve_field(
            lines,
            FIELD_KEYWORDS["id_number"],
            fallback_pattern=ID_NUMBER_PATTERN,
            exclude=competing_keywords(FIELD_KEYWORDS, "id_number"),
        ),
        "date_of_birth": resolve_field(
            lines,
            FIELD_KEYWORDS["date_of_birth"],
            exclude=competing_keywords(FIELD_KEYWORDS, "date_of_birth"),
        ),
        "sex": resolve_field(
            lines,
            FIELD_KEYWORDS["sex"],
            fallback_pattern=SEX_PATTERN,
            exclude=competing_keywords(FIELD_KEYWORDS, "sex"),
        ),
        "date_of_issue": resolve_field(
            lines,
            FIELD_KEYWORDS["date_of_issue"],
            exclude=competing_keywords(FIELD_KEYWORDS, "date_of_issue"),
        ),
        "address": resolve_field(
            lines,
            FIELD_KEYWORDS["address"],
            exclude=competing_keywords(FIELD_KEYWORDS, "address"),
        ),
    }

    # date_of_birth/date_of_issue keyword matches sometimes land on a line
    # that itself has no date pattern (e.g. the label line only) — fall back
    # to the generic date extractor if the keyword path came up empty.
    from .base import extract_date

    if fields["date_of_birth"]["value"] is None:
        fields["date_of_birth"] = extract_date(lines) or empty_field()
    if fields["date_of_issue"]["value"] is None:
        candidate = extract_date(lines)
        # Avoid assigning the same date to both fields when there's only one.
        if candidate and candidate["value"] != fields["date_of_birth"]["value"]:
            fields["date_of_issue"] = candidate

    return fields
