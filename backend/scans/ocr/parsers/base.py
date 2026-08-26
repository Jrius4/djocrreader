"""Shared helpers for turning a PaddleOCR line list into structured fields.

Each parser (national_id.py, drivers_license.py) receives a list of OCR
lines already normalized to:

    [{"text": str, "confidence": float, "bbox": [[x, y], ...]}, ...]

sorted top-to-bottom, and returns a dict of:

    {field_name: {"value": str | None, "confidence": float, "matched_by": str | None}}
"""
import re
from dataclasses import dataclass
from difflib import SequenceMatcher

DATE_PATTERN = re.compile(
    r"\b(\d{1,2}[/\-.]\d{1,2}[/\-.]\d{2,4}|\d{4}[/\-.]\d{1,2}[/\-.]\d{1,2})\b"
)

# Labels and patterns every document type shares. A national ID and a
# licence carry the same name, birth date and address panels, and their
# number is the same unanchored token either way.
NAME_KEYWORDS = ("name", "surname", "full name")
DATE_OF_BIRTH_KEYWORDS = ("date of birth", "dob", "d.o.b", "born")
ADDRESS_KEYWORDS = ("address", "residence")
DOCUMENT_NUMBER_PATTERN = re.compile(r"\b[A-Z0-9]{6,16}\b")


def _line_y(line):
    ys = [point[1] for point in line["bbox"]]
    return sum(ys) / len(ys)


def _fuzzy_contains(haystack, needle, threshold=0.75):
    """True if `needle` appears in `haystack` allowing for OCR misreads."""
    haystack = haystack.lower()
    needle = needle.lower()
    if needle in haystack:
        return True
    # Slide a needle-length window across haystack and fuzzy-compare.
    window = len(needle)
    if window == 0 or len(haystack) < window:
        return False
    for start in range(0, len(haystack) - window + 1):
        chunk = haystack[start : start + window]
        if SequenceMatcher(None, chunk, needle).ratio() >= threshold:
            return True
    return False


def find_line_by_keyword(lines, keywords, threshold=0.75):
    """Return the first line whose text fuzzy-matches any of `keywords`."""
    for line in lines:
        for keyword in keywords:
            if _fuzzy_contains(line["text"], keyword, threshold=threshold):
                return line
    return None


def find_lines_below(lines, anchor_line, max_lines=1, max_y_gap=60):
    """Return up to `max_lines` lines visually below `anchor_line`."""
    anchor_y = _line_y(anchor_line)
    below = [
        line
        for line in lines
        if line is not anchor_line and 0 < _line_y(line) - anchor_y <= max_y_gap
    ]
    below.sort(key=_line_y)
    return below[:max_lines]


def value_after_separator(text, separators=(":", "-")):
    """Return the text after the first matching separator, if any."""
    for sep in separators:
        if sep in text:
            _, _, rest = text.partition(sep)
            rest = rest.strip()
            if rest:
                return rest
    return None


def value_after_keyword_prefix(text, keywords):
    """Return text after an exact (non-fuzzy) keyword match on the same line.

    Handles OCR runs that drop the separator glyph entirely, e.g. "ID
    NoCM12345678AB9C" instead of "ID No: CM12345678AB9C" — a real PP-OCR
    artifact on tightly-kerned label/value pairs, not just a hypothetical.
    """
    lowered = text.lower()
    for keyword in keywords:
        index = lowered.find(keyword.lower())
        if index == -1:
            continue
        rest = text[index + len(keyword) :].lstrip(" :-.\t").strip()
        if rest:
            return rest
    return None


def make_field(value, confidence, matched_by):
    return {"value": value, "confidence": confidence, "matched_by": matched_by}


def empty_field():
    return make_field(None, 0.0, None)


def extract_field_by_keyword(lines, keywords, threshold=0.75):
    """Find a field's value near a keyword-labelled line.

    Tries, in order: text after a separator on the label line itself, text
    right after the keyword when the separator glyph was dropped by OCR,
    then the nearest line below the label. Returns None if no label line
    matches.
    """
    label_line = find_line_by_keyword(lines, keywords, threshold=threshold)
    if label_line is None:
        return None

    same_line_value = value_after_separator(
        label_line["text"]
    ) or value_after_keyword_prefix(label_line["text"], keywords)
    if same_line_value:
        return make_field(same_line_value, label_line["confidence"], "keyword")

    candidates = find_lines_below(lines, label_line, max_lines=1)
    if candidates:
        value_line = candidates[0]
        return make_field(
            value_line["text"].strip(), value_line["confidence"], "keyword"
        )
    return None


def extract_regex(lines, pattern):
    """Fallback: find the first line matching an arbitrary compiled regex."""
    for line in lines:
        match = pattern.search(line["text"])
        if match:
            return make_field(match.group(0), line["confidence"], "pattern")
    return None


def extract_date(lines):
    """Fallback: find the first line that looks like a date, anywhere."""
    return extract_regex(lines, DATE_PATTERN)


def resolve_field(lines, keywords, fallback_pattern=None, threshold=0.75):
    """Try keyword-anchored extraction first, then a regex fallback."""
    result = extract_field_by_keyword(lines, keywords, threshold=threshold)
    if result:
        return result
    if fallback_pattern is not None:
        result = extract_regex(lines, fallback_pattern)
        if result:
            return result
    return empty_field()


@dataclass(frozen=True)
class FieldSpec:
    """How to find one field: its labels, and how to guess without them.

    `is_date` opts the field into the date fallback below.
    """

    key: str
    keywords: tuple[str, ...]
    fallback_pattern: re.Pattern | None = None
    is_date: bool = False


def _fill_missing_dates(fields, specs, lines):
    """Fill date fields the keyword path missed with the first date on the page.

    A date label sometimes sits on a line carrying no date of its own (the
    label line alone), so the generic scanner is the last resort. It always
    returns the *first* date it sees, so a value already claimed by an
    earlier date field is not handed to a later one as well.
    """
    taken = {
        fields[spec.key]["value"]
        for spec in specs
        if spec.is_date and fields[spec.key]["value"]
    }
    for spec in specs:
        if not spec.is_date or fields[spec.key]["value"] is not None:
            continue
        candidate = extract_date(lines)
        if candidate and candidate["value"] not in taken:
            fields[spec.key] = candidate
            taken.add(candidate["value"])


def parse_document(lines, specs):
    """Resolve every spec against `lines`, in the order the specs are given.

    Result order is document order, which the storage layer preserves, so
    the specs should be listed the way the fields appear on the document.
    """
    fields = {
        spec.key: resolve_field(
            lines, spec.keywords, fallback_pattern=spec.fallback_pattern
        )
        for spec in specs
    }
    _fill_missing_dates(fields, specs, lines)
    return fields
