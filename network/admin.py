
from django.contrib import admin

from .models import NetworkMetric


@admin.register(NetworkMetric)
class NetworkMetricAdmin(admin.ModelAdmin):
    list_display = (
        "agent",
        "local_ip",
        "mac_address",
        "server_latency",
        "recorded_at",
    )

    search_fields = (
        "agent__hostname",
        "local_ip",
        "mac_address",
    )

    list_filter = ("recorded_at",)
    list_select_related = ("agent",)
    date_hierarchy = "recorded_at"
    ordering = ("-recorded_at",)
    list_per_page = 50

    readonly_fields = ("recorded_at",)
