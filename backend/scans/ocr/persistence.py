"""Write an engine's result into the relational tables."""
from django.db import transaction

from ..models import ScanField, ScanReading


def persist_run(run, fields, readings):
    """Replace this run's stored rows with a fresh set, atomically.

    Scoped to the run, not the scan, so re-reading with one engine never
    disturbs another engine's results for the same document.
    """
    with transaction.atomic():
        run.readings.all().delete()
        run.fields.all().delete()

        ScanReading.objects.bulk_create([
            ScanReading(run=run, side=side, page_number=page, text=text)
            for side, page, text in readings
        ])
        ScanField.objects.bulk_create([
            ScanField(
                run=run,
                key=key,
                value=field.get("value"),
                confidence=field.get("confidence") or 0.0,
                matched_by=field.get("matched_by") or None,
                side=field.get("side") or None,
            )
            for key, field in fields.items()
        ])
        run.save()
