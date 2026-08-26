"""Combine field candidates read from several images of one document.

A national ID or licence is photographed as two sides, and either side may
also arrive as a multi-page PDF. Each image is parsed independently, so one
document can produce several competing readings of the same field. This
module decides which reading wins.
"""

# How much a match is worth. A keyword hit sat next to a recognised label; a
# pattern hit is an unanchored regex that swept the whole image and is far
# likelier to be wrong. Quality beats confidence: a 70%-confident labelled
# value is worth more than a 95%-confident guess.
#
# The top two tiers come from the vision pipeline. "label" is a label/value
# pair the model emitted as structure rather than one we inferred from
# geometry; "mrz" is a value whose ICAO check digit passed, which is the only
# claim in this project backed by arithmetic instead of proximity.
QUALITY_RANK = {"mrz": 4, "label": 3, "keyword": 2, "pattern": 1, None: 0}


def _score(field):
    if not field.get("value"):
        return (-1, 0.0)
    return (QUALITY_RANK.get(field.get("matched_by"), 0), field.get("confidence", 0.0))


def merge_field_candidates(candidates):
    """Merge per-image field dicts into one, tagging each value with its side.

    `candidates` is an ordered list of `(side, fields)` pairs, where `side` is
    "front" or "back" and `fields` is a parser's output. Earlier entries win
    ties, so pass the front first — when both sides read a field equally well,
    the front is the more authoritative face of the document.

    Every key seen in any candidate is present in the result, so a field found
    on neither side still comes back as an explicit empty.
    """
    merged = {}
    for side, fields in candidates:
        for key, field in fields.items():
            incoming = dict(field)
            # Only claim a side for a value that actually exists; an empty
            # field did not come "from the back" in any meaningful sense.
            incoming["side"] = side if field.get("value") else None

            current = merged.get(key)
            if current is None or _score(incoming) > _score(current):
                merged[key] = incoming
    return merged


def combine_raw_text(sections):
    """Join per-image OCR text, labelling each section when there are several."""
    non_empty = [(label, text) for label, text in sections if text and text.strip()]
    if not non_empty:
        return ""
    if len(non_empty) == 1:
        return non_empty[0][1]
    return "\n\n".join(f"--- {label} ---\n{text}" for label, text in non_empty)


# What a match is worth once OCR confidence is taken into account. A pattern
# hit is an unanchored regex that swept the whole image, so it is discounted
# heavily: on real cards that fallback returns things like "REPUBLIC" as an
# ID number at 96% OCR confidence.
QUALITY_WEIGHT = {"mrz": 1.0, "label": 1.0, "keyword": 1.0, "pattern": 0.35, None: 0.0}


def overall_confidence(fields):
    """Score a reading on how much it found *and* how well it found it.

    Three signals multiplied together:

    * the OCR confidence of each value,
    * the match quality — a labelled hit outranks a regex guess,
    * coverage — the mean is taken over *every* expected field, so the ones
      that found nothing drag the score down.

    Averaging only the fields that matched (the previous behaviour) meant a
    scan finding three pieces of garbage scored higher than one finding five
    good values and missing one. A real Ugandan ID scored 0.86 "success" with
    every field wrong; under this scoring the same reading lands near 0.15.
    """
    if not fields:
        return 0.0

    total = 0.0
    for field in fields.values():
        if not field.get("value"):
            continue
        weight = QUALITY_WEIGHT.get(field.get("matched_by"), 0.0)
        total += (field.get("confidence") or 0.0) * weight

    return total / len(fields)
