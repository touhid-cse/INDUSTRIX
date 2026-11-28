from rest_framework import serializers
from .models import WindowsEvent
from django.conf import settings
import re


SENSITIVE_KEY_PARTS = ("password", "credential", "token", "secret", "passphrase")


def sanitize_event_data(value):
    """Remove sensitive EventData keys recursively before persistence or display."""
    if isinstance(value, dict):
        return {
            key: sanitize_event_data(item)
            for key, item in value.items()
            if not any(part in str(key).lower() for part in SENSITIVE_KEY_PARTS)
        }
    if isinstance(value, list):
        return [sanitize_event_data(item) for item in value]
    return value


def sensitive_event_values(value):
    values = []
    if isinstance(value, dict):
        for key, item in value.items():
            if any(part in str(key).lower() for part in SENSITIVE_KEY_PARTS):
                if isinstance(item, (str, int, float)) and str(item):
                    values.append(str(item))
            else:
                values.extend(sensitive_event_values(item))
    elif isinstance(value, list):
        for item in value:
            values.extend(sensitive_event_values(item))
    return values


def redact_sensitive_event_text(text, event_data):
    for value in sorted(set(sensitive_event_values(event_data)), key=len, reverse=True):
        text = text.replace(value, "[REDACTED]")
    return text


def raw_xml_is_safe(value):
    return not any(
        part in key.lower()
        for key in re.findall(r"(?:Name|name)=['\"]([^'\"]+)['\"]", value)
        for part in SENSITIVE_KEY_PARTS
    )


class WindowsEventSerializer(serializers.ModelSerializer):
    raw_event_xml = serializers.CharField(
        required=False, allow_null=True, allow_blank=True, max_length=16 * 1024
    )

    def validate_raw_event_xml(self, value):
        if value and len(value.encode("utf-8")) > 16 * 1024:
            raise serializers.ValidationError("Raw XML exceeds the 16 KiB limit.")
        return value

    def validate_event_data(self, value):
        if not isinstance(value, (dict, list)):
            raise serializers.ValidationError("EventData must be an object or array.")
        self._sensitive_event_values = sensitive_event_values(value)
        return sanitize_event_data(value)

    def validate(self, attrs):
        message = attrs.get("message") or ""
        for secret in sorted(set(getattr(self, "_sensitive_event_values", [])), key=len, reverse=True):
            message = message.replace(secret, "[REDACTED]")
        attrs["message"] = message
        raw_xml = attrs.get("raw_event_xml")
        agent_status = attrs.get("raw_xml_status", "unavailable")
        if not raw_xml:
            attrs["raw_xml_status"] = (
                agent_status
                if agent_status in {"omitted_sensitive", "omitted_size"}
                else "unavailable"
            )
        elif not getattr(settings, "WINDOWS_EVENT_RAW_XML_ENABLED", False):
            attrs["raw_event_xml"] = None
            attrs["raw_xml_status"] = "unavailable"
        elif not raw_xml_is_safe(raw_xml):
            attrs["raw_event_xml"] = None
            attrs["raw_xml_status"] = "omitted_sensitive"
        else:
            attrs["raw_xml_status"] = "stored"
        return attrs

    class Meta:
        model = WindowsEvent
        fields = [
            "channel",
            "provider",
            "provider_guid",
            "event_id",
            "level",
            "source_level",
            "message",
            "event_timestamp",
            "username",
            "computer_name",
            "record_id",
            "event_data",
            "source_metadata",
            "raw_event_xml",
            "raw_xml_status",
        ]
        extra_kwargs = {
            "provider_guid": {"required": False, "allow_null": True},
            "source_level": {"required": False, "allow_null": True},
            "source_metadata": {"required": False},
            "event_data": {"required": False},
            "raw_xml_status": {"required": False},
        }
