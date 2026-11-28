from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ("agents", "0009_agent_hardware_uuid"),
        (
            "alerts",
            "0003_remove_windowsevent_unique_agent_channel_event_record_and_more",
        ),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[],
            state_operations=[
                migrations.CreateModel(
                    name="WindowsEvent",
                    fields=[
                        (
                            "id",
                            models.BigAutoField(
                                auto_created=True,
                                primary_key=True,
                                serialize=False,
                                verbose_name="ID",
                            ),
                        ),
                        ("channel", models.CharField(max_length=255)),
                        (
                            "provider",
                            models.CharField(
                                blank=True,
                                default="",
                                max_length=255,
                            ),
                        ),
                        ("event_id", models.PositiveIntegerField()),
                        (
                            "level",
                            models.CharField(
                                choices=[
                                    ("critical", "Critical"),
                                    ("error", "Error"),
                                    ("warning", "Warning"),
                                    ("information", "Information"),
                                    ("unknown", "Unknown"),
                                ],
                                default="unknown",
                                max_length=20,
                            ),
                        ),
                        (
                            "message",
                            models.TextField(blank=True, default=""),
                        ),
                        ("event_timestamp", models.DateTimeField()),
                        (
                            "received_at",
                            models.DateTimeField(auto_now_add=True),
                        ),
                        (
                            "username",
                            models.CharField(
                                blank=True,
                                default="",
                                max_length=255,
                            ),
                        ),
                        (
                            "computer_name",
                            models.CharField(
                                blank=True,
                                default="",
                                max_length=255,
                            ),
                        ),
                        ("record_id", models.PositiveBigIntegerField()),
                        (
                            "event_data",
                            models.JSONField(blank=True, default=dict),
                        ),
                        (
                            "agent",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.CASCADE,
                                related_name="windows_events",
                                to="agents.agent",
                            ),
                        ),
                    ],
                    options={
                        "db_table": "alerts_windowsevent",
                        "ordering": ["-event_timestamp"],
                        "indexes": [
                            models.Index(
                                fields=["agent", "-event_timestamp"],
                                name="event_agent_time_idx",
                            ),
                            models.Index(
                                fields=["channel", "event_id"],
                                name="event_channel_id_idx",
                            ),
                            models.Index(
                                fields=["level", "-event_timestamp"],
                                name="event_level_time_idx",
                            ),
                        ],
                        "constraints": [
                            models.UniqueConstraint(
                                fields=[
                                    "agent",
                                    "channel",
                                    "record_id",
                                    "event_timestamp",
                                ],
                                name="unique_agent_channel_record_timestamp",
                            ),
                        ],
                    },
                ),
            ],
        ),
    ]