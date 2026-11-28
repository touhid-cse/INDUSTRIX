"""Utilities for comparing complete hardware inventory snapshots.

This module intentionally records changes only from complete scans. Missing
optional identifiers are handled with deterministic fallback identities; when
available, serial numbers, unique IDs and RAM slot locators are preferred.
"""

import hashlib
import json
from collections import defaultdict

from .models import HardwareChangeHistory


CPU_FIELDS = (
    "processor_brand",
    "processor_name",
    "cpu_cores",
    "cpu_threads",
    "cpu_architecture",
    "cpu_max_frequency_ghz",
)

RAM_FIELDS = (
    "manufacturer",
    "capacity_gb",
    "ram_type",
    "speed_mhz",
    "configured_speed_mhz",
    "serial_number",
    "part_number",
    "slot_locator",
)

DISK_FIELDS = (
    "model",
    "manufacturer",
    "size_gb",
    "media_type",
    "health_status",
    "operational_status",
    "serial_number",
    "unique_id",
    "firmware_version",
    "bus_type",
)

GPU_FIELDS = (
    "name", "manufacturer", "video_processor", "memory_gb",
    "driver_version", "driver_date", "pnp_device_id",
)
NETWORK_ADAPTER_FIELDS = (
    "name", "manufacturer", "mac_address", "adapter_type",
    "speed_mbps", "pnp_device_id",
)


def _clean(value):
    """Convert values to stable JSON-safe primitives."""
    if value is None:
        return None
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (int, float, bool)):
        return value
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def _short_hash(value):
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()[:16]


def _model_component_map(items, component_type):
    """Build stable keys for current RAM or disk rows."""
    prepared = []
    for item in items:
        if component_type == "ram":
            value = {field: _clean(getattr(item, field, None)) for field in RAM_FIELDS}
            stable = value.get("serial_number") or value.get("slot_locator")
            if stable:
                base = f"{('serial' if value.get('serial_number') else 'slot')}:{stable}"
            else:
                base = "fallback:ram:{}:{}".format(
                    value.get("manufacturer") or "unknown",
                    value.get("ram_type") or "unknown",
                )
        else:
            value = {field: _clean(getattr(item, field, None)) for field in DISK_FIELDS}
            stable = value.get("unique_id") or value.get("serial_number")
            if stable:
                base = f"{('unique' if value.get('unique_id') else 'serial')}:{stable}"
            else:
                base = "fallback:disk:{}:{}:{}".format(
                    value.get("manufacturer") or "unknown",
                    value.get("model") or "unknown",
                    value.get("media_type") or "unknown",
                )
        prepared.append((base.casefold(), value))

    return _assign_occurrence_keys(prepared)


def _payload_component_map(items, component_type):
    """Build stable keys for validated incoming RAM or disk dictionaries."""
    prepared = []
    fields = RAM_FIELDS if component_type == "ram" else DISK_FIELDS

    for item in items or []:
        value = {field: _clean(item.get(field)) for field in fields}

        if component_type == "ram":
            stable = value.get("serial_number") or value.get("slot_locator")
            if stable:
                base = f"{('serial' if value.get('serial_number') else 'slot')}:{stable}"
            else:
                base = "fallback:ram:{}:{}".format(
                    value.get("manufacturer") or "unknown",
                    value.get("ram_type") or "unknown",
                )
        else:
            stable = value.get("unique_id") or value.get("serial_number")
            if stable:
                base = f"{('unique' if value.get('unique_id') else 'serial')}:{stable}"
            else:
                base = "fallback:disk:{}:{}:{}".format(
                    value.get("manufacturer") or "unknown",
                    value.get("model") or "unknown",
                    value.get("media_type") or "unknown",
                )

        prepared.append((base.casefold(), value))

    return _assign_occurrence_keys(prepared)


def _assign_occurrence_keys(prepared):
    """Keep duplicate modules/disks distinct without assuming unique models."""
    grouped = defaultdict(list)
    for base, value in prepared:
        grouped[base].append(value)

    result = {}
    for base, values in grouped.items():
        values.sort(key=_canonical)
        for index, value in enumerate(values, start=1):
            key = f"{base}#{index}"
            result[key] = {
                "identifier": key[:255],
                "value": value,
            }
    return result


def _simple_component_map(items, fields, component_type, from_model=False):
    """Build stable keys for GPU and network adapter snapshots."""
    prepared = []
    for item in items or []:
        get_value = (lambda key: getattr(item, key, None)) if from_model else item.get
        value = {field: _clean(get_value(field)) for field in fields}
        stable = value.get("pnp_device_id") or value.get("mac_address")
        base = (
            f"device:{stable}"
            if stable
            else f"fallback:{component_type}:{(value.get('name') or 'unknown').casefold()}"
        )
        prepared.append((base.casefold(), value))
    return _assign_occurrence_keys(prepared)


def snapshot_from_hardware_model(hardware):
    """Build the previous snapshot from persisted current inventory."""
    if hardware is None:
        return {
            "cpu": {}, "ram": {}, "disk": {}, "gpu": {},
            "motherboard": {}, "network_adapter": {}, "bios": {},
        }

    cpu_value = {
        field: _clean(getattr(hardware, field))
        for field in CPU_FIELDS
    }
    cpu = {}
    if cpu_value.get("processor_name") or cpu_value.get("processor_brand"):
        cpu["cpu:processor"] = {
            "identifier": "cpu:processor",
            "value": cpu_value,
        }

    ram = _model_component_map(
        hardware.ram_modules.all(), "ram"
    )
    if hardware.total_ram_gb is not None:
        total_value = {"total_ram_gb": _clean(hardware.total_ram_gb)}
        ram["ram:total-capacity"] = {
            "identifier": "ram:total-capacity",
            "value": total_value,
        }

    disk = _model_component_map(
        hardware.physical_disks.all(), "disk"
    )

    motherboard_value = {
        field: _clean(getattr(hardware, field))
        for field in (
            "motherboard_manufacturer", "motherboard_model",
            "motherboard_product", "motherboard_serial_number",
        )
    }
    motherboard = {}
    if any(motherboard_value.values()):
        motherboard["motherboard:system"] = {
            "identifier": "motherboard:system", "value": motherboard_value,
        }

    bios_value = {
        field: _clean(getattr(hardware, field))
        for field in ("bios_manufacturer", "bios_version", "bios_release_date")
    }
    bios = {}
    if any(bios_value.values()):
        bios["bios:firmware"] = {
            "identifier": "bios:firmware", "value": bios_value,
        }

    gpu = _simple_component_map(hardware.gpus.all(), GPU_FIELDS, "gpu", True)
    network_adapter = _simple_component_map(
        hardware.network_adapters.all(), NETWORK_ADAPTER_FIELDS,
        "network_adapter", True,
    )

    return {
        "cpu": cpu, "ram": ram, "disk": disk, "gpu": gpu,
        "motherboard": motherboard, "network_adapter": network_adapter,
        "bios": bios,
    }


def snapshot_from_validated_data(validated_data):
    """Build the new snapshot from serializer-validated request data."""
    cpu_value = {
        field: _clean(validated_data.get(field))
        for field in CPU_FIELDS
    }
    cpu = {}
    if cpu_value.get("processor_name") or cpu_value.get("processor_brand"):
        cpu["cpu:processor"] = {
            "identifier": "cpu:processor",
            "value": cpu_value,
        }

    ram = _payload_component_map(validated_data.get("ram_modules", []), "ram")
    total_ram = validated_data.get("total_ram_gb")
    if total_ram is not None:
        ram["ram:total-capacity"] = {
            "identifier": "ram:total-capacity",
            "value": {"total_ram_gb": _clean(total_ram)},
        }

    disk = _payload_component_map(
        validated_data.get("physical_disks", []), "disk"
    )

    motherboard_value = {
        field: _clean(validated_data.get(field))
        for field in (
            "motherboard_manufacturer", "motherboard_model",
            "motherboard_product", "motherboard_serial_number",
        )
    }
    motherboard = {}
    if any(motherboard_value.values()):
        motherboard["motherboard:system"] = {
            "identifier": "motherboard:system", "value": motherboard_value,
        }

    bios_value = {
        field: _clean(validated_data.get(field))
        for field in ("bios_manufacturer", "bios_version", "bios_release_date")
    }
    bios = {}
    if any(bios_value.values()):
        bios["bios:firmware"] = {
            "identifier": "bios:firmware", "value": bios_value,
        }

    gpu = _simple_component_map(
        validated_data.get("gpus", []), GPU_FIELDS, "gpu"
    )
    network_adapter = _simple_component_map(
        validated_data.get("network_adapters", []),
        NETWORK_ADAPTER_FIELDS, "network_adapter",
    )

    return {
        "cpu": cpu, "ram": ram, "disk": disk, "gpu": gpu,
        "motherboard": motherboard, "network_adapter": network_adapter,
        "bios": bios,
    }


def build_change_records(agent, previous_snapshot, new_snapshot, batch_id):
    """Return unsaved HardwareChangeHistory objects for detected changes."""
    component_types = {
        "cpu": "cpu",
        "ram": "ram",
        "disk": "disk",
        "gpu": "gpu",
        "motherboard": "motherboard",
        "network_adapter": "network_adapter",
        "bios": "bios",
    }
    changes = []

    for snapshot_key, component_type in component_types.items():
        previous_items = previous_snapshot.get(snapshot_key, {})
        new_items = new_snapshot.get(snapshot_key, {})

        for key in sorted(previous_items.keys() - new_items.keys()):
            old = previous_items[key]
            changes.append(HardwareChangeHistory(
                agent=agent,
                batch_id=batch_id,
                component_type=component_type,
                change_type="removed",
                component_identifier=old["identifier"],
                previous_value=old["value"],
                new_value={},
                source="inventory_scan",
            ))

        for key in sorted(new_items.keys() - previous_items.keys()):
            new = new_items[key]
            changes.append(HardwareChangeHistory(
                agent=agent,
                batch_id=batch_id,
                component_type=component_type,
                change_type="added",
                component_identifier=new["identifier"],
                previous_value={},
                new_value=new["value"],
                source="inventory_scan",
            ))

        for key in sorted(previous_items.keys() & new_items.keys()):
            old = previous_items[key]
            new = new_items[key]
            if _canonical(old["value"]) != _canonical(new["value"]):
                changes.append(HardwareChangeHistory(
                    agent=agent,
                    batch_id=batch_id,
                    component_type=component_type,
                    change_type="modified",
                    component_identifier=new["identifier"],
                    previous_value=old["value"],
                    new_value=new["value"],
                    source="inventory_scan",
                ))

    return changes
