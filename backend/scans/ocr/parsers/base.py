"""Shared helpers for turning a PaddleOCR line list into structured fields.

Each parser (national_id.py, drivers_license.py) receives a list of OCR
lines already normalized to:

    [{"text": str, "confidence": float, "bbox": [[x, y], ...]}, ...]

sorted top-to-bottom, and returns a dict of:

    {field_name: {"value": str | None, "confidence": float, "matched_by": str | None}}
"""
import re
from difflib import SequenceMatcher

DATE_PATTERN = re.compile(
    r"\b(\d{1,2}[/\-.]\d{1,2}[/\-.]\d{2,4}|\d{4}[/\-.]\d{1,2}[/\-.]\d{1,2})\b"
)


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
    """Return the best line matching any of `keywords`.

    An exact substring match anywhere in the document beats a fuzzy match,
    rather than simply taking the first line that clears the threshold.

    Without that precedence a loose keyword hijacks a line another field owns
    outright: "place of birth" scores 0.79 against "Date of Birth: 12/05/1990",
    over the 0.75 threshold, so `address` would return the date of birth even
    though an exact "Address:" line sits further down the card. Fuzzy matching
    exists for OCR misreads ("Date cf Birth"), so it should only apply once no
    label was read cleanly.
    """
    lowered = [(line, line["text"].lower()) for line in lines]

    for line, text in lowered:
        for keyword in keywords:
            if keyword.lower() in text:
                return line

    for line, text in lowered:
        for keyword in keywords:
            if _fuzzy_contains(text, keyword, threshold=threshold):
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
        return {
            "value": same_line_value,
            "confidence": label_line["confidence"],
            "matched_by": "keyword",
        }

    candidates = find_lines_below(lines, label_line, max_lines=1)
    if candidates:
        value_line = candidates[0]
        return {
            "value": value_line["text"].strip(),
            "confidence": value_line["confidence"],
            "matched_by": "keyword",
        }
    return None


def extract_date(lines):
    """Fallback: find the first line that looks like a date, anywhere."""
    for line in lines:
        match = DATE_PATTERN.search(line["text"])
        if match:
            return {
                "value": match.group(0),
                "confidence": line["confidence"],
                "matched_by": "pattern",
            }
    return None


def extract_regex(lines, pattern):
    """Fallback: find the first line matching an arbitrary compiled regex."""
    for line in lines:
        match = pattern.search(line["text"])
        if match:
            return {
                "value": match.group(0),
                "confidence": line["confidence"],
                "matched_by": "pattern",
            }
    return None


def empty_field():
    return {"value": None, "confidence": 0.0, "matched_by": None}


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
