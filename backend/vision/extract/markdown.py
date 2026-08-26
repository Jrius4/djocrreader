"""Normalize the model's markdown into clean, ordered text lines.

GLM-OCR emits a page as markdown, so its output carries decoration the picking
layer would otherwise trip over: a value inside a fenced block, a heading marked
with '#', a label emphasised as '**Name:**' (which never matches a
'label: value' regex), and multi-column data laid out as a pipe table.

Every rule here removes decoration only. Nothing reorders, merges, or discards
content — the raw markdown is stored verbatim on VisionPage, and this is the
view the extractors read.
"""
import re

FENCE = re.compile(r"^\s*```")
HEADING = re.compile(r"^\s{0,3}#{1,6}\s*")
BULLET = re.compile(r"^\s{0,3}(?:[-*+]|\d{1,2}[.)])\s+")
EMPHASIS = re.compile(r"(\*\*|__|\*|_|`)")
# A table separator row: | --- | :---: | etc. Carries no content.
TABLE_RULE = re.compile(r"^\s*\|?[\s:|-]+\|[\s:|-]*$")
LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")


def to_lines(markdown):
    """Return the page's text as an ordered list of clean, non-empty lines."""
    lines = []
    for raw in (markdown or "").splitlines():
        if FENCE.match(raw):
            # Fences wrap content rather than being content. Keep what is
            # inside them: GLM often wraps the entire page in one fence.
            continue
        if TABLE_RULE.match(raw) and "|" in raw:
            continue

        if _is_table_row(raw):
            lines.extend(_split_table_row(raw))
            continue

        cleaned = _clean(raw)
        if cleaned:
            lines.append(cleaned)
    return lines


def _is_table_row(raw):
    """A pipe table row, not a line that merely contains a pipe."""
    stripped = raw.strip()
    return stripped.startswith("|") and stripped.count("|") >= 2


def _split_table_row(raw):
    """One line per cell — a table row is several fields, not one string."""
    cells = [_clean(cell) for cell in raw.strip().strip("|").split("|")]
    return [cell for cell in cells if cell]


def _clean(raw):
    text = raw.replace(" ", " ")
    text = HEADING.sub("", text)
    text = BULLET.sub("", text)
    text = LINK.sub(r"\1", text)
    text = EMPHASIS.sub("", text)
    # A markdown hard break is two trailing spaces; nothing downstream wants it.
    return text.strip()
