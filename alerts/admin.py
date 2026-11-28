
from django.contrib import admin

from .models import Alert


@admin.register(Alert)
class AlertAdmin(admin.ModelAdmin):
    list_display = (
        "title",
        "agent",
        "severity",
        "is_resolved",
        "created_at",
    )

    list_filter = (
        "severity",
        "is_resolved",
        "created_at",
    )

    search_fields = (
        "title",
        "message",
        "agent__hostname",
    )

    readonly_fields = ("created_at",)
    ordering = ("-created_at",)
    list_per_page = 50
