from django.db import migrations, models


class Migration(migrations.Migration):
    """Add the optional back-of-document image.

    Nullable and blank so every existing single-sided scan stays valid.
    """

    dependencies = [
        ("scans", "0002_rename_image_to_file"),
    ]

    operations = [
        migrations.AddField(
            model_name="scan",
            name="back_file",
            field=models.FileField(
                blank=True, null=True, upload_to="scans/%Y/%m/%d/"
            ),
        ),
    ]
