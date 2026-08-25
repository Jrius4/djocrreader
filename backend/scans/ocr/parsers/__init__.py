from . import drivers_license, national_id

PARSERS = {
    "national_id": national_id.parse,
    "drivers_license": drivers_license.parse,
}


def parse_fields(document_type, lines):
    """Dispatch to the parser for `document_type`; empty dict if unknown."""
    parser = PARSERS.get(document_type)
    if parser is None:
        return {}
    return parser(lines)
