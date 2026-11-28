
from django.contrib import admin, messages
from django.db import transaction

from .models import WindowsEvent


@admin.register(WindowsEvent)
class WindowsEventAdmin(admin.ModelAdmin):
    list_display = (
        "event_id",
        "channel",
        "provider",
        "level",
        "category",
        "normalized_severity",
        "classification_status",
        "agent",
        "event_timestamp",
        "record_id",
    )

    list_filter = (
        "channel",
        "level",
        "provider",
        "event_timestamp",
        "category",
        "normalized_severity",
        "classification_status",
    )

    search_fields = (
        "agent__hostname",
        "channel",
        "provider",
        "message",
        "username",
        "computer_name",
        "event_id",
        "record_id",
    )

    readonly_fields = (
        "agent",
        "channel",
        "provider",
        "event_id",
        "level",
        "message",
        "event_timestamp",
        "received_at",
        "username",
        "computer_name",
        "record_id",
        "event_data",
        "source_level",
        "provider_guid",
        "source_metadata",
        "raw_event_xml",
        "raw_xml_status",
        "category",
        "subcategory",
        "event_type",
        "normalized_severity",
        "classification_status",
        "summary",
        "parsed_data",
        "classification_rule_id",
        "classification_version",
        "event_signature",
    )

    fieldsets = (
        (
            "Event Information",
            {
                "fields": (
                    "agent",
                    "channel",
                    "provider",
                    "event_id",
                    "level",
                    "event_timestamp",
                    "received_at",
                )
            },
        ),
        (
            "Event Details",
            {
                "fields": (
                    "message",
                    "username",
                    "computer_name",
                    "record_id",
                    "event_data",
                    "source_level",
                    "provider_guid",
                    "source_metadata",
                    "raw_xml_status",
                    "raw_event_xml",
                    "category",
                    "subcategory",
                    "event_type",
                    "normalized_severity",
                    "classification_status",
                    "summary",
                    "parsed_data",
                    "classification_rule_id",
                    "classification_version",
                    "event_signature",
                )
            },
        ),
    )

    ordering = ("-event_timestamp",)
    list_per_page = 50
    actions = ["delete_selected_events"]

    @admin.action(description="Delete selected Windows Events")
    def delete_selected_events(self, request, queryset):
        if not request.user.is_superuser:
            self.message_user(
                request,
                "Only superusers can delete Windows Events.",
                level=messages.ERROR,
            )
            return

        count = queryset.count()

        with transaction.atomic():
            queryset.delete()

        self.message_user(
            request,
            f"{count} Windows Event(s) deleted successfully.",
            level=messages.SUCCESS,
        )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser

    def get_fieldsets(self, request, obj=None):
        fieldsets = super().get_fieldsets(request, obj)
        if request.user.is_superuser:
            return fieldsets
        return tuple(
            (title, {**options, "fields": tuple(
                field for field in options.get("fields", ())
                if field not in {"raw_event_xml", "source_metadata"}
            )})
            for title, options in fieldsets
        )
