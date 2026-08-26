from . import drivers_license, national_id

PARSERS = {
    "national_id": national_id.parse,
    "drivers_license": drivers_license.parse,
}


class UnsupportedDocumentTypeError(ValueError):
    """Raised when no parser is registered for a document type."""


def parse_fields(document_type, lines):
    """Dispatch to the parser registered for `document_type`."""
    parser = PARSERS.get(document_type)
    if parser is None:
        raise UnsupportedDocumentTypeError(
            f"No OCR parser is registered for document type {document_type!r}."
        )
    return parser(lines)
