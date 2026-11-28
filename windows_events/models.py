from django.db import models
from agents.models import Agent


class WindowsEvent(models.Model):
    LEVEL_CHOICES = [
        ("critical", "Critical"),
        ("error", "Error"),
        ("warning", "Warning"),
        ("information", "Information"),
        ("unknown", "Unknown"),
    ]

    NORMALIZED_SEVERITY_CHOICES = [
        ("informational", "Informational"),
        ("warning", "Warning"),
        ("error", "Error"),
        ("critical", "Critical"),
    ]

    RAW_XML_STATUS_CHOICES = [
        ("unavailable", "Unavailable"),
        ("stored", "Stored"),
        ("omitted_sensitive", "Omitted: sensitive data"),
        ("omitted_size", "Omitted: size limit"),
    ]

    CLASSIFICATION_STATUS_CHOICES = [
        ("classified", "Classified"),
        ("unclassified", "Unclassified"),
        ("ambiguous", "Ambiguous"),
    ]

    agent = models.ForeignKey(
        Agent,
        on_delete=models.PROTECT,
        related_name="windows_events",
    )
    channel = models.CharField(max_length=255)
    provider = models.CharField(max_length=255, blank=True, default="")
    provider_guid = models.CharField(
        max_length=64,
        null=True,
        blank=True,
        default=None,
    )
    event_id = models.PositiveIntegerField()
    level = models.CharField(
        max_length=20,
        choices=LEVEL_CHOICES,
        default="unknown",
    )
    message = models.TextField(blank=True, default="")
    event_timestamp = models.DateTimeField()
    received_at = models.DateTimeField(auto_now_add=True)
    username = models.CharField(max_length=255, blank=True, default="")
    computer_name = models.CharField(max_length=255, blank=True, default="")
    record_id = models.PositiveBigIntegerField()
    event_data = models.JSONField(default=dict, blank=True)
    source_level = models.PositiveSmallIntegerField(null=True, blank=True)
    source_metadata = models.JSONField(default=dict, blank=True)
    raw_event_xml = models.TextField(null=True, blank=True, default=None)
    raw_xml_status = models.CharField(
        max_length=32,
        choices=RAW_XML_STATUS_CHOICES,
        default="unavailable",
    )
    category = models.CharField(max_length=100, default="Other")
    subcategory = models.CharField(max_length=100, blank=True, default="")
    event_type = models.CharField(max_length=100, blank=True, default="")
    normalized_severity = models.CharField(
        max_length=20,
        choices=NORMALIZED_SEVERITY_CHOICES,
        null=True,
        blank=True,
    )
    classification_status = models.CharField(
        max_length=20,
        choices=CLASSIFICATION_STATUS_CHOICES,
        default="unclassified",
    )
    summary = models.TextField(blank=True, default="")
    parsed_data = models.JSONField(default=dict, blank=True)
    classification_rule_id = models.CharField(max_length=150, blank=True, default="")
    classification_version = models.CharField(max_length=32, blank=True, default="")
    event_signature = models.CharField(max_length=64, blank=True, default="")

    class Meta:
        db_table = "alerts_windowsevent"
        ordering = ["-event_timestamp"]
        constraints = [
            models.UniqueConstraint(
                fields=[
                    "agent",
                    "channel",
                    "record_id",
                    "event_timestamp",
                ],
                name="unique_agent_channel_record_timestamp",
            ),
        ]
        indexes = [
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
            models.Index(
                fields=["agent", "category", "-event_timestamp"],
                name="event_agent_category_time_idx",
            ),
            models.Index(
                fields=["agent", "normalized_severity", "-event_timestamp"],
                name="event_agent_severity_time_idx",
            ),
            models.Index(
                fields=["provider", "channel", "event_id"],
                name="event_provider_channel_id_idx",
            ),
        ]

    def __str__(self):
        return (
            f"{self.agent.hostname} - "
            f"{self.channel} - Event ID {self.event_id}"
        )
