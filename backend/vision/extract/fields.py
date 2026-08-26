"""Turn one page of model output into the project's field schema.

Three sources feed each field, and they are not equal:

    mrz      a value whose ICAO check digit passed. Verified, not guessed.
    label    the model emitted "Surname: OKELLO" and the label matches a field.
    keyword  the existing parsers found a value next to a recognised label.
    pattern  an unanchored regex swept the page. The weakest claim we make.

They are merged by that ranking, which lives in scans.ocr.merge alongside the
scores the classical pipeline already uses — one vocabulary, not two.

Field *keys* are identical to the classical pipeline's, so the frontend renders
either source through the same DOCUMENT_SPECS. What differs is provenance.
"""
from scans.ocr.merge import QUALITY_RANK
from scans.ocr.parsers import PARSERS, parse_fields
from scans.ocr.parsers.base import _fuzzy_contains
from scans.ocr.parsers.drivers_license import FIELD_KEYWORDS as LICENSE_KEYWORDS
from scans.ocr.parsers.national_id import FIELD_KEYWORDS as ID_KEYWORDS

from . import mrz as mrz_module
from .pairs import extract as extract_pairs

MRZ = "mrz"
LABEL = "label"

# Synthetic geometry for the line list handed to the classical parsers. They
# read y-coordinates, so the step has to stay under find_lines_below's
# max_y_gap of 60 or the "value on the line below the label" rule never fires.
LINE_HEIGHT = 12
LINE_STEP = 20
LINE_WIDTH = 1000

KEYWORDS_BY_TYPE = {
    "national_id": ID_KEYWORDS,
    "drivers_license": LICENSE_KEYWORDS,
}


def to_line_records(lines, confidence):
    """Wrap plain strings in the line-list contract the OCR engines emit.

    See scans/ocr/engines/__init__.py: {"text", "confidence", "bbox"} with a
    4-point bbox, sorted top to bottom. A VLM gives no coordinates, so these
    are ordinal — they encode reading order and nothing else, which is exactly
    what the parsers use them for.
    """
    records = []
    for index, text in enumerate(lines):
        top = index * LINE_STEP
        bottom = top + LINE_HEIGHT
        records.append({
            "text": text,
            "confidence": confidence,
            "bbox": [[0, top], [LINE_WIDTH, top], [LINE_WIDTH, bottom], [0, bottom]],
        })
    return records


def fields_from_pairs(pairs, document_type, confidence):
    """Promote label/value pairs whose label names a field we care about."""
    keywords = KEYWORDS_BY_TYPE.get(document_type)
    if not keywords:
        return {}

    resolved = {}
    for label, value in pairs:
        key = match_label(label, keywords)
        if key is None or not value:
            continue
        # Earlier pairs win: a document's first mention of a label is the
        # printed field, later ones tend to be repeats in a footer or the MRZ
        # transliteration.
        if key in resolved:
            continue
        resolved[key] = {
            "value": value,
            "confidence": confidence,
            "matched_by": LABEL,
        }
    return resolved


def match_label(label, keywords):
    """Which field, if any, this label names.

    Exact containment first, fuzzy second, longest keyword wins. That ordering
    is not stylistic — it is the guard against the collision base.py documents:
    "place of birth" scores 0.82 against "date of birth", well above any usable
    fuzzy threshold. Because "place of birth" is itself an exact keyword (for
    `address`), the exact pass claims it and returns before fuzzy matching can
    hand a birthplace to the date-of-birth field.

    The fuzzy threshold sits above the parsers' 0.75 on purpose. This compares
    a short label to a short keyword, which is a far cleaner signal than
    base.py's sliding window over a whole line — and a wrong answer here is
    promoted to `label` quality, outranking the correct keyword match.
    """
    lowered = label.strip().lower().rstrip(":")
    if not lowered:
        return None

    best = None
    for key, options in keywords.items():
        for keyword in options:
            if keyword.lower() in lowered:
                if best is None or len(keyword) > best[1]:
                    best = (key, len(keyword))
    if best:
        return best[0]

    for key, options in keywords.items():
        for keyword in options:
            if _fuzzy_contains(lowered, keyword.lower(), threshold=0.80):
                if best is None or len(keyword) > best[1]:
                    best = (key, len(keyword))
    return best[0] if best else None


def fields_from_mrz(result):
    """MRZ values, restricted to the keys this document type actually has."""
    if result is None:
        return {}
    return {
        key: {"value": value, "confidence": 1.0, "matched_by": MRZ}
        for key, value in result.fields.items()
        if value
    }


def merge_sources(*sources):
    """Highest-quality claim wins; equal quality keeps the earlier source."""
    merged = {}
    for source in sources:
        for key, field in source.items():
            if not field.get("value"):
                continue
            current = merged.get(key)
            if current is None or _rank(field) > _rank(current):
                merged[key] = dict(field)
    return merged


def _rank(field):
    return (
        QUALITY_RANK.get(field.get("matched_by"), 0),
        field.get("confidence") or 0.0,
    )


def extract_page(markdown_lines, document_type, confidence):
    """Everything one page contributes: (fields, mrz_result, line_records).

    Order matters. The MRZ is split out first so its 30-character string never
    competes with the ID-number field — an unanchored [A-Z0-9]{6,16} loves it.
    """
    mrz_lines, plain_lines = mrz_module.split(markdown_lines)
    mrz_result = mrz_module.decode(mrz_lines)

    pairs, _loose = extract_pairs(plain_lines)
    line_records = to_line_records(plain_lines, confidence)

    parsed = parse_fields(document_type, line_records) if document_type in PARSERS else {}

    fields = merge_sources(
        fields_from_mrz(mrz_result),
        fields_from_pairs(pairs, document_type, confidence),
        parsed,
    )

    # Every key the document type defines must be present, so a field found
    # nowhere still reports as an explicit empty rather than going missing.
    for key in parsed:
        fields.setdefault(key, {"value": None, "confidence": 0.0, "matched_by": None})

    return fields, mrz_result, line_records


def flag_disagreements(fields, mrz_result):
    """Mark fields where the printed value contradicts a verified MRZ value.

    Only meaningful when the MRZ *won* nothing for that key — if MRZ supplied
    the value there is nothing to disagree with. A mismatch is a real signal
    (a misread, or a document whose printed face and MRZ do not match), so it
    is surfaced rather than silently resolved.
    """
    if mrz_result is None:
        return fields
    for key, verified in mrz_result.fields.items():
        field = fields.get(key)
        if not field or not field.get("value"):
            continue
        if field.get("matched_by") == MRZ:
            continue
        if _comparable(field["value"]) != _comparable(verified):
            field["disagrees_with_mrz"] = True
    return fields


def _comparable(value):
    return "".join(character for character in (value or "").upper() if character.isalnum())
