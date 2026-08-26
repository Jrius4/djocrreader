import re

from .base import (
    ADDRESS_KEYWORDS,
    DATE_OF_BIRTH_KEYWORDS,
    DOCUMENT_NUMBER_PATTERN,
    NAME_KEYWORDS,
    FieldSpec,
    parse_document,
)

SEX_PATTERN = re.compile(r"\b(MALE|FEMALE|[MF])\b", re.IGNORECASE)

# Listed in the order the fields appear on the card.
FIELD_SPECS = (
    FieldSpec("full_name", NAME_KEYWORDS),
    FieldSpec(
        "id_number",
        ("id no", "id number", "card no"),
        fallback_pattern=DOCUMENT_NUMBER_PATTERN,
    ),
    FieldSpec("date_of_birth", DATE_OF_BIRTH_KEYWORDS, is_date=True),
    FieldSpec("sex", ("sex", "gender"), fallback_pattern=SEX_PATTERN),
    FieldSpec(
        "date_of_issue",
        ("date of issue", "issued", "issue date"),
        is_date=True,
    ),
    FieldSpec("address", ADDRESS_KEYWORDS),
)


def parse(lines):
    """Extract national-ID fields from a normalized OCR line list."""
    return parse_document(lines, FIELD_SPECS)
