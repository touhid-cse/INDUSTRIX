from django.db import migrations


def reset_hardware_baseline(apps, schema_editor):
    HardwareConfiguration = apps.get_model("agents", "HardwareConfiguration")
    HardwareConfiguration.objects.using(schema_editor.connection.alias).update(
        inventory_initialized=False
    )


class Migration(migrations.Migration):

    dependencies = [
        ("agents", "0014_backfill_software_registry_install_dates"),
    ]

    operations = [
        migrations.RemoveField(
            model_name="agent",
            name="current_folder",
        ),
        migrations.RemoveField(
            model_name="agent",
            name="previous_folder",
        ),
        migrations.DeleteModel(
            name="AgentFolder",
        ),
        # New stable hardware identifiers change RAM/disk comparison keys.
        # Re-baseline once to avoid false remove/add events after deployment.
        migrations.RunPython(reset_hardware_baseline, migrations.RunPython.noop),
    ]
