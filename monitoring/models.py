
from django.db import models
from agents.models import Agent


class HardwareMetric(models.Model):
    agent = models.ForeignKey(
        Agent,
        on_delete=models.CASCADE,
        related_name="hardware_metrics"
    )

    cpu_usage = models.FloatField(default=0)
    ram_total = models.FloatField(default=0)
    ram_used = models.FloatField(default=0)
    ram_percent = models.FloatField(default=0)

    disk_total = models.FloatField(default=0)
    disk_used = models.FloatField(default=0)
    disk_free = models.FloatField(default=0)
    disk_percent = models.FloatField(default=0)

    uptime = models.FloatField(default=0)
    recorded_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.agent.hostname} - {self.recorded_at}"


class LogicalDriveMetric(models.Model):
    """Capacity and usage information for each logical drive."""

    agent = models.ForeignKey(
        Agent,
        on_delete=models.CASCADE,
        related_name="logical_drive_metrics"
    )

    drive_letter = models.CharField(max_length=10)
    filesystem = models.CharField(max_length=32, blank=True, default="")
    total_bytes = models.BigIntegerField(default=0)
    used_bytes = models.BigIntegerField(default=0)
    free_bytes = models.BigIntegerField(default=0)
    usage_percent = models.FloatField(default=0)

    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["drive_letter"]
        indexes = [
            models.Index(fields=["agent", "drive_letter", "-recorded_at"])
        ]

    def __str__(self):
        return f"{self.agent.hostname} - {self.drive_letter}"


class DiskIOMetric(models.Model):
    """Physical disk I/O performance counters."""

    agent = models.ForeignKey(
        Agent,
        on_delete=models.CASCADE,
        related_name="disk_io_metrics"
    )

    disk_name = models.CharField(max_length=100)

    read_bytes_per_sec = models.FloatField(default=0)
    write_bytes_per_sec = models.FloatField(default=0)

    read_iops = models.FloatField(default=0)
    write_iops = models.FloatField(default=0)

    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["disk_name"]
        indexes = [
            models.Index(fields=["agent", "-recorded_at"])
        ]

    def __str__(self):
        return f"{self.agent.hostname} - {self.disk_name}"


class ProcessMetric(models.Model):
    """Top resource-consuming processes."""

    agent = models.ForeignKey(
        Agent,
        on_delete=models.CASCADE,
        related_name="process_metrics"
    )

    pid = models.PositiveIntegerField()
    process_name = models.CharField(max_length=255)

    cpu_percent = models.FloatField(default=0)
    memory_percent = models.FloatField(default=0)
    memory_bytes = models.BigIntegerField(default=0)

    read_bytes = models.BigIntegerField(default=0)
    write_bytes = models.BigIntegerField(default=0)

    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-cpu_percent"]
        indexes = [
            models.Index(fields=["agent", "-recorded_at"])
        ]

    def __str__(self):
        return f"{self.agent.hostname} - {self.process_name} ({self.pid})"
