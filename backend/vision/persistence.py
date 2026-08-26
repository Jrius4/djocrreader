"""Write a read's rows in one transaction."""
from django.db import transaction

from .models import MrzRecord, VisionField, VisionPage


def persist_read(read, result):
    """Replace this read's stored rows with a fresh set, atomically.

    Re-running a read replaces its rows rather than accumulating copies, so the
    table always reflects one answer per document.
    """
    with transaction.atomic():
        read.pages.all().delete()
        read.fields.all().delete()
        MrzRecord.objects.filter(read=read).delete()

        VisionPage.objects.bulk_create([
            VisionPage(
                read=read,
                side=page.side,
                page_number=page.page_number,
                raw_markdown=page.raw_markdown,
                text=page.text,
                latency_ms=page.latency_ms,
            )
            for page in result.pages
        ])

        VisionField.objects.bulk_create([
            VisionField(
                read=read,
                key=key,
                value=field.get("value"),
                confidence=field.get("confidence") or 0.0,
                matched_by=field.get("matched_by") or None,
                side=field.get("side") or None,
                disagrees_with_mrz=bool(field.get("disagrees_with_mrz")),
            )
            for key, field in result.fields.items()
        ])

        if result.mrz is not None:
            MrzRecord.objects.create(
                read=read,
                format=result.mrz.format,
                lines="\n".join(result.mrz.lines),
                document_number=result.mrz.document_number,
                document_number_valid=result.mrz.document_number_valid,
                birth_date_valid=result.mrz.birth_date_valid,
                expiry_date_valid=result.mrz.expiry_date_valid,
                composite_valid=result.mrz.composite_valid,
            )

        read.save()
