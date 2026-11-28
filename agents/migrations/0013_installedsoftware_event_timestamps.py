from django.db import migrations, models


def backfill_installed_at(apps, schema_editor):
    InstalledSoftware = apps.get_model("agents", "InstalledSoftware")
    SoftwareHistory = apps.get_model("agents", "SoftwareHistory")
    database = schema_editor.connection.alias

    for software in InstalledSoftware.objects.using(database).all().iterator():
        def latest_event(action):
            return (
                SoftwareHistory.objects.using(database)
                .filter(
                    agent_id=software.agent_id,
                    software_key=software.software_key,
                    action=action,
                )
                .order_by("-detected_at")
                .values_list("detected_at", flat=True)
                .first()
            )

        latest_install = latest_event("installed")
        software.uninstalled_at = latest_event("uninstalled")
        software.updated_at = latest_event("updated")
        software.installed_at = latest_install or software.first_seen
        software.save(update_fields=["installed_at", "uninstalled_at", "updated_at"])


class Migration(migrations.Migration):

    dependencies = [
        ("agents", "0012_hardwareconfiguration_platform_and_adapters"),
    ]

    operations = [
        migrations.AddField(
            model_name="installedsoftware",
            name="installed_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="installedsoftware",
            name="uninstalled_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="installedsoftware",
            name="updated_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.RunPython(backfill_installed_at, migrations.RunPython.noop),
    ]
