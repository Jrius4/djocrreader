"""Compare what an extractor read against human-verified ground truth.

Kept separate from the management command so the comparison rules are unit
testable on their own.
"""
import re
import unicodedata

# Outcomes, worst last. `spurious` is deliberately its own category: reading a
# value that is not on the document at all is more dangerous than reading
# nothing, because it looks like a successful result. The regex fallback
# returning "REPUBLIC" as an ID number is exactly this.
EXACT = "exact"
NORMALIZED = "normalized"
CORRECT_ABSENT = "correct_absent"
MISSED = "missed"
WRONG = "wrong"
SPURIOUS = "spurious"

OUTCOMES = [EXACT, NORMALIZED, CORRECT_ABSENT, MISSED, WRONG, SPURIOUS]
CORRECT = {EXACT, NORMALIZED, CORRECT_ABSENT}

_PUNCT = re.compile(r"[^\w\s]", re.UNICODE)
_SPACE = re.compile(r"\s+")

# Day-first, as used on Kenyan and Ugandan documents.
_DMY = re.compile(r"^(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2,4})$")
_YMD = re.compile(r"^(\d{4})[/.\-](\d{1,2})[/.\-](\d{1,2})$")


def normalize(value):
    """Loose comparison form: unicode-folded, unpunctuated, single-spaced."""
    if value is None:
        return ""
    text = unicodedata.normalize("NFKD", str(value))
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = _PUNCT.sub(" ", text)
    return _SPACE.sub(" ", text).strip().casefold()


def normalize_date(value):
    """Return an ISO date string, or None when the value is not a date.

    Lets 14/03/1990, 14.03.1990 and 1990-03-14 compare equal — the same date
    appears in all three forms across these documents.
    """
    if not value:
        return None
    text = str(value).strip()

    match = _YMD.match(text)
    if match:
        year, month, day = match.groups()
    else:
        match = _DMY.match(text)
        if not match:
            return None
        day, month, year = match.groups()
        if len(year) == 2:
            # Two-digit years on ID documents are birth or issue dates, never
            # far future, so pivot on the current century.
            year = f"20{year}" if int(year) < 50 else f"19{year}"

    try:
        day, month, year = int(day), int(month), int(year)
    except ValueError:
        return None
    if not (1 <= month <= 12 and 1 <= day <= 31):
        return None
    return f"{year:04d}-{month:02d}-{day:02d}"


def _strip_class_prefix(value):
    """A pattern-matched licence class keeps the literal word: "CLASS B"."""
    return re.sub(r"^\s*class\b[:\s]*", "", str(value or ""), flags=re.IGNORECASE)


FIELD_NORMALIZERS = {"license_class": _strip_class_prefix}


def compare(key, read_value, truth_value):
    """Classify one field's reading against its ground truth."""
    pre = FIELD_NORMALIZERS.get(key, lambda v: v)
    read_raw = "" if read_value is None else str(read_value)
    truth_raw = "" if truth_value is None else str(truth_value)

    read_has = bool(read_raw.strip())
    truth_has = bool(truth_raw.strip())

    if not truth_has:
        return CORRECT_ABSENT if not read_has else SPURIOUS
    if not read_has:
        return MISSED

    if read_raw == truth_raw:
        return EXACT

    read_norm = normalize(pre(read_raw))
    truth_norm = normalize(pre(truth_raw))
    if read_norm == truth_norm:
        return NORMALIZED

    read_date = normalize_date(read_raw)
    if read_date and read_date == normalize_date(truth_raw):
        return NORMALIZED

    return WRONG


def summarize(rows):
    """Aggregate (key, outcome) pairs into per-field and overall tallies.

    Returns {key: {outcome: count, ..., "n": int, "accuracy": float}} with an
    extra "__all__" entry.
    """
    per_field = {}
    for key, outcome in rows:
        bucket = per_field.setdefault(key, {o: 0 for o in OUTCOMES})
        bucket[outcome] += 1

    totals = {o: 0 for o in OUTCOMES}
    for bucket in per_field.values():
        for outcome in OUTCOMES:
            totals[outcome] += bucket[outcome]

    def finish(bucket):
        n = sum(bucket[o] for o in OUTCOMES)
        correct = sum(bucket[o] for o in CORRECT)
        return {**bucket, "n": n, "accuracy": (correct / n) if n else 0.0}

    result = {key: finish(bucket) for key, bucket in per_field.items()}
    result["__all__"] = finish(totals)
    return result
