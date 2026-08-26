"""Split a page's lines into label/value pairs and leftovers.

Ported from parseContent() in the source package's glm-ocr-bench.html, which is
where this logic was actually validated against real documents. Two shapes cover
almost everything a VLM emits for an identity document:

    Surname: OKELLO             -> an explicit pair on one line
    DATE OF BIRTH               -> a label line...
    14/03/1990                  -> ...and its value on the next

The second rule is the fragile one, and it carries two guards. A label pairs
with the following line only when that line is neither a label itself (we are
inside a run of stacked labels, and nothing says which is which) nor an inline
pair of its own (otherwise a heading like "NATIONAL IDENTITY CARD" swallows the
first real field — which is exactly what it did on the fixtures before the
guard existed).

Anything unpaired is returned as `loose` — not discarded. The keyword/geometry
parsers in scans.ocr.parsers still get every line, so a value this module fails
to pair is not lost, only unpromoted.

That backstop is why this module stays conservative. The hardest real case is a
run of stacked ALL-CAPS labels whose values are also ALL-CAPS ("SURNAME" /
"OKELLO" / "GIVEN NAMES" / "JOHN"): nothing in the text alone distinguishes a
label from a value there. Rather than guess — a wrong pair would be promoted to
`label` quality and outrank the correct answer — we decline, and
extract_field_by_keyword() resolves it properly using each field's competing
keywords.
"""
import re

# A label is a short, mostly-alphabetic run before a colon. The character class
# allows the punctuation that appears in real labels (D.O.B, ID No., Father's).
INLINE_PAIR = re.compile(r"^([A-Za-z][A-Za-z ./'&-]{1,40}?):\s*(.*)$")

# "Looks like a label": no lowercase letters, at least one uppercase, short.
# Deliberately loose — it is a heuristic gate, and the guard above is what
# stops it from over-firing.
LABEL_LINE = re.compile(r"^[^a-z]*$")
MAX_LABEL_LENGTH = 42


def looks_like_label(text):
    if not text or len(text) >= MAX_LABEL_LENGTH:
        return False
    if not LABEL_LINE.match(text):
        return False
    return any(character.isupper() for character in text)


def extract(lines):
    """Return (pairs, loose).

    `pairs` is an ordered list of (label, value) with both sides stripped.
    "Surname:" with nothing after the colon is the two-line shape wearing a
    colon, so it takes the line below; a label with nothing usable after it at
    all stays loose rather than pairing with an empty string.

    `loose` is every line that formed no pair, in original order.
    """
    pairs = []
    loose = []

    index = 0
    total = len(lines)
    while index < total:
        current = lines[index]

        match = INLINE_PAIR.match(current)
        if match:
            label, value = match.group(1).strip(), match.group(2).strip()
            if value:
                pairs.append((label, value))
            else:
                # "Surname:" with the value on the next line is the two-line
                # shape wearing a colon. Treat it as such.
                following = lines[index + 1] if index + 1 < total else None
                if following and not looks_like_label(following) and not INLINE_PAIR.match(following):
                    pairs.append((label, following.strip()))
                    index += 2
                    continue
                loose.append(current)
            index += 1
            continue

        following = lines[index + 1] if index + 1 < total else None
        if (
            looks_like_label(current)
            and following
            # Two guards, both of which caught a real misfire on the fixtures.
            # A following line that also looks like a label means we are inside
            # a run of stacked labels, where nothing in the text says which is
            # which. A following line that is itself a "Label: value" pair is
            # that pair, not this line's value — otherwise a heading like
            # "NATIONAL IDENTITY CARD" swallows the first real field.
            and not looks_like_label(following)
            and not INLINE_PAIR.match(following)
        ):
            pairs.append((current.strip(), following.strip()))
            index += 2
            continue

        loose.append(current)
        index += 1

    return pairs, loose
