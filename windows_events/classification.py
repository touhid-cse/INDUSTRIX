"""Versioned, provider-aware Windows Event classification rules."""

from copy import deepcopy


CATALOG_VERSION = "1"

# Keep this catalog deliberately small. Add rules only after verifying the
# provider/channel/ID combination against authoritative event documentation.
RULES = (
    {
        "id": "windows.system.kernel_power.unclean_restart",
        "version": "1",
        "channel": "System",
        "provider": "Microsoft-Windows-Kernel-Power",
        "event_id": 41,
        "result": {
            "category": "System",
            "subcategory": "shutdown",
            "event_type": "unclean_restart",
            "normalized_severity": None,
            "summary": "Windows reported a restart without a clean shutdown.",
            "parsed_data": {},
        },
    },
    {
        "id": "windows.system.user32.restart_initiated",
        "version": "1",
        "channel": "System",
        "provider": "User32",
        "event_id": 1074,
        "result": {
            "category": "System",
            "subcategory": "shutdown",
            "event_type": "restart_initiated",
            "normalized_severity": None,
            "summary": "A process or user initiated a shutdown or restart.",
            "parsed_data": {},
        },
    },
    {
        "id": "windows.system.eventlog.unexpected_shutdown",
        "version": "1",
        "channel": "System",
        "provider": "EventLog",
        "event_id": 6008,
        "result": {
            "category": "System",
            "subcategory": "shutdown",
            "event_type": "unexpected_shutdown",
            "normalized_severity": None,
            "summary": "Windows reported that the previous shutdown was unexpected.",
            "parsed_data": {},
        },
    },
)


def classify_event(event):
    """Return deterministic normalized values; unknown tuples remain unclassified."""
    same_id = [
        rule for rule in RULES
        if rule["channel"] == event.get("channel")
        and rule["event_id"] == event.get("event_id")
    ]
    candidates = [rule for rule in same_id if rule["provider"] == event.get("provider")]

    ambiguous = len(candidates) > 1 or (
        not event.get("provider") and bool(same_id)
    )
    payload = event.get("event_data") or {}
    matched = []
    for rule in candidates:
        conditions = rule.get("conditions", {})
        missing = any(key not in payload for key in conditions)
        if missing:
            ambiguous = True
        elif all(payload.get(key) == value for key, value in conditions.items()):
            matched.append(rule)

    if ambiguous or len(matched) != 1:
        return {
            "category": "Other",
            "subcategory": "",
            "event_type": "",
            "normalized_severity": None,
            "classification_status": "ambiguous" if ambiguous or len(matched) > 1 else "unclassified",
            "summary": "",
            "parsed_data": {},
            "classification_rule_id": "",
            "classification_version": CATALOG_VERSION,
        }

    rule = matched[0]
    return {
        **deepcopy(rule["result"]),
        "classification_status": "classified",
        "classification_rule_id": rule["id"],
        "classification_version": rule["version"],
    }
