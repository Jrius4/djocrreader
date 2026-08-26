import re

from .base import (
    ADDRESS_KEYWORDS,
    DATE_OF_BIRTH_KEYWORDS,
    DOCUMENT_NUMBER_PATTERN,
    NAME_KEYWORDS,
    FieldSpec,
    parse_document,
)

LICENSE_CLASS_PATTERN = re.compile(r"\bCLASS[:\s]*([A-Z0-9]{1,3})\b", re.IGNORECASE)

# Listed in the order the fields appear on the licence.
FIELD_SPECS = (
    FieldSpec("full_name", NAME_KEYWORDS),
    FieldSpec(
        "license_number",
        ("license no", "licence no", "dl no", "license number"),
        fallback_pattern=DOCUMENT_NUMBER_PATTERN,
    ),
    FieldSpec("date_of_birth", DATE_OF_BIRTH_KEYWORDS, is_date=True),
    FieldSpec(
        "expiry_date",
        ("expiry", "expiration", "valid until", "exp date"),
        is_date=True,
    ),
    FieldSpec(
        "license_class",
        ("class", "category"),
        fallback_pattern=LICENSE_CLASS_PATTERN,
    ),
    FieldSpec("address", ADDRESS_KEYWORDS),
)


def parse(lines):
    """Extract driver's-license fields from a normalized OCR line list."""
    return parse_document(lines, FIELD_SPECS)
