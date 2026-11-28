
from django.contrib import admin

from .models import (
    HardwareMetric,
    LogicalDriveMetric,
    DiskIOMetric,
    ProcessMetric,
)


@admin.register(HardwareMetric)
class HardwareMetricAdmin(admin.ModelAdmin):
    list_display = (
        "agent",
        "cpu_usage",
        "ram_percent",
        "disk_percent",
        "uptime",
        "recorded_at",
    )

    list_filter = ("recorded_at",)
    search_fields = ("agent__hostname",)
    list_select_related = ("agent",)
    date_hierarchy = "recorded_at"
    ordering = ("-recorded_at",)
    list_per_page = 50


@admin.register(LogicalDriveMetric)
class LogicalDriveMetricAdmin(admin.ModelAdmin):
    list_display = (
        "agent",
        "drive_letter",
        "total_bytes",
        "used_bytes",
        "free_bytes",
        "usage_percent",
        "recorded_at",
    )

    list_filter = ("drive_letter", "recorded_at")
    search_fields = ("agent__hostname", "drive_letter")
    list_select_related = ("agent",)
    date_hierarchy = "recorded_at"
    ordering = ("-recorded_at",)
    list_per_page = 50


@admin.register(DiskIOMetric)
class DiskIOMetricAdmin(admin.ModelAdmin):
    list_display = (
        "agent",
        "disk_name",
        "read_bytes_per_sec",
        "write_bytes_per_sec",
        "read_iops",
        "write_iops",
        "recorded_at",
    )

    list_filter = ("disk_name", "recorded_at")
    search_fields = ("agent__hostname", "disk_name")
    list_select_related = ("agent",)
    date_hierarchy = "recorded_at"
    ordering = ("-recorded_at",)
    list_per_page = 50


@admin.register(ProcessMetric)
class ProcessMetricAdmin(admin.ModelAdmin):
    list_display = (
        "agent",
        "pid",
        "process_name",
        "cpu_percent",
        "memory_percent",
        "memory_bytes",
        "recorded_at",
    )

    list_filter = ("recorded_at",)
    search_fields = (
        "agent__hostname",
        "process_name",
        "pid",
    )

    list_select_related = ("agent",)
    date_hierarchy = "recorded_at"
    ordering = ("-recorded_at",)
    list_per_page = 50
