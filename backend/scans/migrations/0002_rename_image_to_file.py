from django.db import migrations, models


class Migration(migrations.Migration):
    """Rename Scan.image -> Scan.file and widen it to a FileField.

    The field stopped being image-only once PDF uploads were wired in;
    ImageField's Pillow validation actively rejected them. Validation now
    lives in ScanCreateSerializer.validate_file.
    """

    dependencies = [
        ("scans", "0001_initial"),
    ]

    operations = [
        migrations.RenameField(
            model_name="scan",
            old_name="image",
            new_name="file",
        ),
        migrations.AlterField(
            model_name="scan",
            name="file",
            field=models.FileField(upload_to="scans/%Y/%m/%d/"),
        ),
    ]
