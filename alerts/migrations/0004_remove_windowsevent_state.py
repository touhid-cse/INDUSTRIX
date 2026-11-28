
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        (
            "alerts",
            "0003_remove_windowsevent_unique_agent_channel_event_record_and_more",
        ),
        (
            "windows_events",
            "0001_initial",
        ),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[],
            state_operations=[
                migrations.DeleteModel(name="WindowsEvent"),
            ],
        ),
    ]
