from datetime import datetime

from django.db import migrations
from django.utils import timezone


def parse_registry_install_date(value):
    value = str(value or "").strip()
    for date_format in (
        "%Y%m%d",
        "%Y-%m-%d",
        "%Y/%m/%d",
        "%m/%d/%Y",
        "%Y-%m-%d %H:%M:%S",
    ):
        try:
            parsed = datetime.strptime(value, date_format)
        except ValueError:
            continue
        return timezone.make_aware(parsed, timezone.get_current_timezone())
    return None


def backfill_registry_dates(apps, schema_editor):
    InstalledSoftware = apps.get_model("agents", "InstalledSoftware")
    database = schema_editor.connection.alias
    updates = []

    for software in InstalledSoftware.objects.using(database).all().iterator():
        installed_at = parse_registry_install_date(software.install_date)
        if installed_at:
            software.installed_at = installed_at
            updates.append(software)

        if len(updates) >= 500:
            InstalledSoftware.objects.using(database).bulk_update(
                updates, ["installed_at"]
            )
            updates.clear()

    if updates:
        InstalledSoftware.objects.using(database).bulk_update(
            updates, ["installed_at"]
        )


class Migration(migrations.Migration):

    dependencies = [
        ("agents", "0013_installedsoftware_event_timestamps"),
    ]

    operations = [
        migrations.RunPython(backfill_registry_dates, migrations.RunPython.noop),
    ]
