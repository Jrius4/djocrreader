from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('vision', '0002_alter_visionread_error_code'),
    ]

    operations = [
        migrations.AlterField(
            model_name='visionread',
            name='reader',
            field=models.CharField(
                choices=[('glm', 'GLM-OCR'), ('ollama', 'Ollama')],
                default='glm', max_length=32,
            ),
        ),
    ]
