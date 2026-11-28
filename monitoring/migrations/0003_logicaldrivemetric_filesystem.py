from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("monitoring", "0002_diskiometric_logicaldrivemetric_processmetric"),
    ]

    operations = [
        migrations.AddField(
            model_name="logicaldrivemetric",
            name="filesystem",
            field=models.CharField(blank=True, default="", max_length=32),
        ),
    ]
