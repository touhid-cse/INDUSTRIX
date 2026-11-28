from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("agents", "0011_hardwareconfiguration_inventory_initialized_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="hardwareconfiguration",
            name="motherboard_manufacturer",
            field=models.CharField(blank=True, max_length=150),
        ),
        migrations.AddField(
            model_name="hardwareconfiguration",
            name="motherboard_model",
            field=models.CharField(blank=True, max_length=255),
        ),
        migrations.AddField(
            model_name="hardwareconfiguration",
            name="motherboard_product",
            field=models.CharField(blank=True, max_length=255),
        ),
        migrations.AddField(
            model_name="hardwareconfiguration",
            name="motherboard_serial_number",
            field=models.CharField(blank=True, max_length=150),
        ),
        migrations.AddField(
            model_name="hardwareconfiguration",
            name="bios_manufacturer",
            field=models.CharField(blank=True, max_length=150),
        ),
        migrations.AddField(
            model_name="hardwareconfiguration",
            name="bios_version",
            field=models.CharField(blank=True, max_length=255),
        ),
        migrations.AddField(
            model_name="hardwareconfiguration",
            name="bios_release_date",
            field=models.CharField(blank=True, max_length=50),
        ),
        migrations.CreateModel(
            name="GPU",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(blank=True, max_length=255)),
                ("manufacturer", models.CharField(blank=True, max_length=150)),
                ("video_processor", models.CharField(blank=True, max_length=255)),
                ("memory_gb", models.FloatField(blank=True, null=True)),
                ("driver_version", models.CharField(blank=True, max_length=100)),
                ("driver_date", models.CharField(blank=True, max_length=50)),
                ("pnp_device_id", models.CharField(blank=True, max_length=500)),
                ("hardware", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="gpus", to="agents.hardwareconfiguration")),
            ],
        ),
        migrations.CreateModel(
            name="NetworkAdapter",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(blank=True, max_length=255)),
                ("manufacturer", models.CharField(blank=True, max_length=150)),
                ("mac_address", models.CharField(blank=True, max_length=50)),
                ("adapter_type", models.CharField(blank=True, max_length=100)),
                ("speed_mbps", models.BigIntegerField(blank=True, null=True)),
                ("pnp_device_id", models.CharField(blank=True, max_length=500)),
                ("hardware", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="network_adapters", to="agents.hardwareconfiguration")),
            ],
        ),
    ]
