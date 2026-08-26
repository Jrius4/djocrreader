import re

from django.db import migrations

# raw_ocr_text was stored as one blob, with per-side headers only when more
# than one image was read. Split it back apart so nothing is lost.
SECTION = re.compile(r"^--- (.+?) ---$", re.MULTILINE)


def _split_sections(text):
    """Yield (side, page_number, text) from a legacy raw_ocr_text blob."""
    if not text or not text.strip():
        return

    matches = list(SECTION.finditer(text))
    if not matches:
        yield ("front", 1, text.strip())
        return

    for index, match in enumerate(matches):
        start = match.end()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        label = match.group(1).strip()

        side = "back" if label.lower().startswith("back") else "front"
        page_match = re.search(r"p(\d+)$", label)
        page_number = int(page_match.group(1)) if page_match else 1

        body = text[start:end].strip()
        if body:
            yield (side, page_number, body)


def backfill(apps, schema_editor):
    Scan = apps.get_model("scans", "Scan")
    ScanReading = apps.get_model("scans", "ScanReading")
    ScanField = apps.get_model("scans", "ScanField")

    readings, fields = [], []
    for scan in Scan.objects.all().iterator():
        seen_pages = set()
        for side, page_number, body in _split_sections(scan.raw_ocr_text):
            # The unique constraint is (scan, side, page); a malformed legacy
            # blob could collide, so keep the first and skip duplicates.
            if (side, page_number) in seen_pages:
                continue
            seen_pages.add((side, page_number))
            readings.append(
                ScanReading(
                    scan=scan, side=side, page_number=page_number, text=body
                )
            )

        for key, field in (scan.extracted_fields or {}).items():
            if not isinstance(field, dict):
                continue
            fields.append(
                ScanField(
                    scan=scan,
                    key=key,
                    value=field.get("value"),
                    confidence=field.get("confidence") or 0.0,
                    matched_by=field.get("matched_by") or None,
                    # Rows written before two-sided support carry no side.
                    side=field.get("side") or None,
                )
            )

    ScanReading.objects.bulk_create(readings, batch_size=500)
    ScanField.objects.bulk_create(fields, batch_size=500)


def restore(apps, schema_editor):
    """Rebuild the JSON blobs from the rows, so this migration reverses."""
    Scan = apps.get_model("scans", "Scan")

    for scan in Scan.objects.all().iterator():
        readings = list(scan.readings.order_by("id"))
        if len(readings) <= 1:
            scan.raw_ocr_text = readings[0].text if readings else ""
        else:
            scan.raw_ocr_text = "\n\n".join(
                f"--- {r.side.title()} p{r.page_number} ---\n{r.text}"
                for r in readings
            )

        scan.extracted_fields = {
            f.key: {
                "value": f.value,
                "confidence": f.confidence,
                "matched_by": f.matched_by,
                "side": f.side,
            }
            for f in scan.fields.order_by("id")
        }
        scan.save(update_fields=["raw_ocr_text", "extracted_fields"])


class Migration(migrations.Migration):
    dependencies = [
        ("scans", "0004_add_reading_and_field_tables"),
    ]

    operations = [
        migrations.RunPython(backfill, restore),
    ]
