from django.db import migrations, models


class Migration(migrations.Migration):
    """Drop the denormalized blobs now that the rows are the source of truth.

    Runs after 0005 has copied everything into ScanReading and ScanField.
    Reversing recreates the columns; 0005's reverse then refills them.
    """

    dependencies = [
        ("scans", "0005_backfill_readings_and_fields"),
    ]

    operations = [
        migrations.RemoveField(model_name="scan", name="extracted_fields"),
        migrations.RemoveField(model_name="scan", name="raw_ocr_text"),
    ]
