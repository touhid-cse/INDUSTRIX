
from rest_framework import serializers

from .models import (
    HardwareMetric,
    LogicalDriveMetric,
    DiskIOMetric,
    ProcessMetric,
)


class HardwareMetricSerializer(serializers.ModelSerializer):
    class Meta:
        model = HardwareMetric
        fields = [
            "cpu_usage",
            "ram_total",
            "ram_used",
            "ram_percent",
            "disk_total",
            "disk_used",
            "disk_free",
            "disk_percent",
            "uptime",
            "recorded_at",
        ]
        read_only_fields = ["recorded_at"]


class LogicalDriveMetricSerializer(serializers.ModelSerializer):
    class Meta:
        model = LogicalDriveMetric
        fields = [
            "drive_letter",
            "filesystem",
            "total_bytes",
            "used_bytes",
            "free_bytes",
            "usage_percent",
            "recorded_at",
        ]
        read_only_fields = ["recorded_at"]


class DiskIOMetricSerializer(serializers.ModelSerializer):
    class Meta:
        model = DiskIOMetric
        fields = [
            "disk_name",
            "read_bytes_per_sec",
            "write_bytes_per_sec",
            "read_iops",
            "write_iops",
            "recorded_at",
        ]
        read_only_fields = ["recorded_at"]


class ProcessMetricSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProcessMetric
        fields = [
            "pid",
            "process_name",
            "cpu_percent",
            "memory_percent",
            "memory_bytes",
            "read_bytes",
            "write_bytes",
            "recorded_at",
        ]
        read_only_fields = ["recorded_at"]
