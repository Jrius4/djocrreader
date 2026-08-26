from django.db import migrations

# Everything stored so far was produced by Tesseract.
LEGACY_ENGINE = "tesseract"


def backfill(apps, schema_editor):
    Scan = apps.get_model("scans", "Scan")
    ExtractionRun = apps.get_model("scans", "ExtractionRun")
    ScanReading = apps.get_model("scans", "ScanReading")
    ScanField = apps.get_model("scans", "ScanField")

    for scan in Scan.objects.all().iterator():
        run = ExtractionRun.objects.create(
            scan=scan,
            engine=LEGACY_ENGINE,
            status=scan.status,
            overall_confidence=scan.overall_confidence,
            processing_time_ms=scan.processing_time_ms,
            error_message=scan.error_message,
        )
        ScanReading.objects.filter(scan=scan).update(run=run)
        ScanField.objects.filter(scan=scan).update(run=run)


def restore(apps, schema_editor):
    """Fold the primary run's summary back onto the scan and drop the runs."""
    Scan = apps.get_model("scans", "Scan")
    ExtractionRun = apps.get_model("scans", "ExtractionRun")

    for scan in Scan.objects.all().iterator():
        run = (
            ExtractionRun.objects.filter(scan=scan, engine=LEGACY_ENGINE).first()
            or ExtractionRun.objects.filter(scan=scan).first()
        )
        if run is None:
            continue
        scan.overall_confidence = run.overall_confidence
        scan.processing_time_ms = run.processing_time_ms
        scan.save(update_fields=["overall_confidence", "processing_time_ms"])

    ExtractionRun.objects.all().delete()


class Migration(migrations.Migration):
    dependencies = [
        ("scans", "0008_add_extraction_run"),
    ]

    operations = [
        migrations.RunPython(backfill, restore),
    ]
