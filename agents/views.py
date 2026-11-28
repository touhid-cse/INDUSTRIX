from datetime import datetime
from uuid import UUID, uuid4

from django.db import transaction
from django.utils import timezone

from rest_framework.decorators import api_view
from rest_framework.response import Response
from rest_framework import status

from .models import (
    Agent,
    HardwareConfiguration,
    HardwareChangeHistory,
    InstalledSoftware,
    SoftwareHistory,
)

from .serializers import (
    AgentSerializer,
    HardwareConfigurationSerializer,
    HardwareChangeHistorySerializer,
    SoftwareHistorySerializer,
)

from .services import record_agent_heartbeat
from .hardware_history import (
    build_change_records,
    snapshot_from_hardware_model,
    snapshot_from_validated_data,
)


def _software_install_datetime(value):
    """Parse common Windows uninstall-registry InstallDate representations."""
    value = str(value or "").strip()
    for date_format in (
        "%Y%m%d",
        "%Y-%m-%d",
        "%Y/%m/%d",
        "%m/%d/%Y",
        "%Y-%m-%d %H:%M:%S",
    ):
        try:
            parsed = datetime.strptime(value, date_format)
        except ValueError:
            continue
        return timezone.make_aware(parsed, timezone.get_current_timezone())
    return None


# =====================================================
# AGENT REGISTRATION
# =====================================================

@api_view(["POST"])
def register_agent(request):
    """
    Register a new Agent by SMBIOS UUID, or reuse an existing Agent.
    """

    hardware_uuid_value = request.data.get("hardware_uuid")
    supplied_agent_id = request.data.get("agent_id")

    if not hardware_uuid_value:
        return Response(
            {"error": "hardware_uuid is required"},
            status=status.HTTP_400_BAD_REQUEST
        )

    try:
        hardware_uuid = UUID(str(hardware_uuid_value))
    except (ValueError, TypeError, AttributeError):
        return Response(
            {"error": "Invalid hardware_uuid"},
            status=status.HTTP_400_BAD_REQUEST
        )

    if hardware_uuid.int == 0:
        return Response(
            {"error": "Invalid all-zero SMBIOS UUID"},
            status=status.HTTP_400_BAD_REQUEST
        )

    agent_id = None

    if supplied_agent_id:
        try:
            agent_id = UUID(str(supplied_agent_id))
        except (ValueError, TypeError, AttributeError):
            return Response(
                {"error": "Invalid agent_id"},
                status=status.HTTP_400_BAD_REQUEST
            )

    with transaction.atomic():

        identity_data = {"hardware_uuid": str(hardware_uuid)}
        for field in ("hostname", "username", "os_version", "ip_address", "mac_address"):
            if field in request.data:
                identity_data[field] = request.data.get(field)

        existing_hardware_agent = (
            Agent.objects.select_for_update()
            .filter(hardware_uuid=hardware_uuid)
            .first()
        )

        if existing_hardware_agent:

            if (
                agent_id is not None
                and existing_hardware_agent.agent_id != agent_id
            ):
                return Response(
                    {
                        "error": (
                            "This hardware_uuid is already associated "
                            "with another Agent ID."
                        )
                    },
                    status=status.HTTP_409_CONFLICT
                )

            agent = existing_hardware_agent
            identity_serializer = AgentSerializer(
                agent,
                data=identity_data,
                partial=True,
            )
            if not identity_serializer.is_valid():
                return Response(
                    identity_serializer.errors,
                    status=status.HTTP_400_BAD_REQUEST,
                )
            identity_serializer.save()
            created = False

        elif agent_id is not None:

            try:
                agent = (
                    Agent.objects.select_for_update()
                    .get(agent_id=agent_id)
                )

            except Agent.DoesNotExist:
                return Response(
                    {
                        "error": (
                            "The supplied legacy agent_id was not found. "
                            "Registration was not completed."
                        )
                    },
                    status=status.HTTP_404_NOT_FOUND
                )

            if agent.hardware_uuid is not None:
                return Response(
                    {
                        "error": (
                            "This Agent already has a different "
                            "hardware_uuid."
                        )
                    },
                    status=status.HTTP_409_CONFLICT
                )

            identity_serializer = AgentSerializer(
                agent,
                data=identity_data,
                partial=True,
            )
            if not identity_serializer.is_valid():
                return Response(
                    identity_serializer.errors,
                    status=status.HTTP_400_BAD_REQUEST,
                )
            identity_serializer.save()
            created = False

        else:

            creation_data = {
                "hardware_uuid": str(hardware_uuid),
                "hostname": request.data.get("hostname", ""),
                "username": request.data.get("username", ""),
                "os_version": request.data.get("os_version", ""),
                "ip_address": request.data.get("ip_address"),
                "mac_address": request.data.get("mac_address", ""),
            }
            serializer = AgentSerializer(data=creation_data)

            if not serializer.is_valid():
                return Response(
                    serializer.errors,
                    status=status.HTTP_400_BAD_REQUEST
                )

            agent = serializer.save()
            created = True

    return Response(
        {
            "message": (
                "Agent registered successfully"
                if created
                else "Existing Agent identified successfully"
            ),
            "agent_id": str(agent.agent_id),
            "hardware_uuid": str(agent.hardware_uuid),
            "hostname": agent.hostname,
            "created": created,
            "reused_existing_agent": not created
        },
        status=(
            status.HTTP_201_CREATED
            if created
            else status.HTTP_200_OK
        )
    )


# =====================================================
# AGENT HEARTBEAT
# =====================================================

@api_view(["POST"])
def agent_heartbeat(request, agent_id):

    try:
        result = record_agent_heartbeat(agent_id)

    except Agent.DoesNotExist:
        return Response(
            {"error": "Agent not found"},
            status=status.HTTP_404_NOT_FOUND
        )

    agent = result["agent"]
    current_time = result["last_seen"]

    return Response(
        {
            "message": "Heartbeat received successfully",
            "hostname": agent.hostname,
            "status": agent.status,
            "last_seen": timezone.localtime(
                current_time
            ).isoformat(),
            "downtime_resolved": result["downtime_resolved"],
            "downtime_seconds": result["downtime_seconds"]
        },
        status=status.HTTP_200_OK
    )


# =====================================================
# HARDWARE CONFIGURATION + CHANGE HISTORY
# =====================================================

@api_view(["POST"])
def submit_hardware_configuration(request, agent_id):
    """
    Save the Agent's current hardware inventory and, when the Agent confirms
    a complete scan, compare it with the previous inventory and record changes.

    Backward compatibility:
    - Old Agents may omit inventory_complete.
    - Their scalar hardware fields are accepted.
    - For an existing inventory, component rows are preserved unless a complete
      scan is explicitly confirmed. This prevents false removals from partial
      CIM/PowerShell collection failures.
    - A newly created inventory may store non-empty RAM/Disk rows as baseline.

    New Agent contract:
        inventory_complete: true
        ram_modules: [...]
        physical_disks: [...]
        gpus: [...]
        network_adapters: [...]

    The Agent must set inventory_complete=true only after all required
    hardware component collections have completed successfully.
    """

    inventory_complete = request.data.get("inventory_complete") is True

    if inventory_complete:
        required_complete_fields = (
            "processor_brand",
            "processor_name",
            "cpu_cores",
            "cpu_threads",
            "cpu_architecture",
            "cpu_max_frequency_ghz",
            "total_ram_gb",
            "ram_modules",
            "physical_disks",
            "motherboard_manufacturer",
            "motherboard_model",
            "motherboard_product",
            "motherboard_serial_number",
            "bios_manufacturer",
            "bios_version",
            "bios_release_date",
            "gpus",
            "network_adapters",
        )
        missing_fields = [
            field for field in required_complete_fields
            if field not in request.data
        ]
        if missing_fields:
            return Response(
                {
                    "error": "Complete inventory is missing required fields",
                    "missing_fields": missing_fields,
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        if not isinstance(request.data.get("ram_modules"), list):
            return Response(
                {"error": "ram_modules must be a list for a complete scan"},
                status=status.HTTP_400_BAD_REQUEST
            )

        if not isinstance(request.data.get("physical_disks"), list):
            return Response(
                {"error": "physical_disks must be a list for a complete scan"},
                status=status.HTTP_400_BAD_REQUEST
            )

        for field in ("gpus", "network_adapters"):
            if not isinstance(request.data.get(field), list):
                return Response(
                    {"error": f"{field} must be a list for a complete scan"},
                    status=status.HTTP_400_BAD_REQUEST,
                )

    with transaction.atomic():
        try:
            agent = (
                Agent.objects.select_for_update()
                .get(agent_id=agent_id)
            )
        except Agent.DoesNotExist:
            return Response(
                {"error": "Agent not found"},
                status=status.HTTP_404_NOT_FOUND
            )

        hardware, hardware_created = HardwareConfiguration.objects.get_or_create(
            agent=agent
        )
        hardware = HardwareConfiguration.objects.select_for_update().get(
            pk=hardware.pk
        )

        # For legacy Agents, update child rows only on the initial baseline.
        # For new Agents, update rows only when a complete scan is confirmed.
        update_components = inventory_complete or hardware_created

        serializer = HardwareConfigurationSerializer(
            hardware,
            data=request.data,
            context={"update_components": update_components},
        )

        if not serializer.is_valid():
            if hardware_created:
                hardware.delete()
            return Response(
                serializer.errors,
                status=status.HTTP_400_BAD_REQUEST
            )

        history_created = []
        baseline_created = False
        batch_id = uuid4() if inventory_complete else None

        if inventory_complete:
            new_snapshot = snapshot_from_validated_data(
                serializer.validated_data
            )

            if hardware.inventory_initialized:
                previous_snapshot = snapshot_from_hardware_model(hardware)
                history_created = build_change_records(
                    agent=agent,
                    previous_snapshot=previous_snapshot,
                    new_snapshot=new_snapshot,
                    batch_id=batch_id,
                )
            else:
                # First complete scan establishes a baseline, not a set of
                # artificial ADDED events for every component in the PC.
                baseline_created = True

        serializer.save()

        if inventory_complete:
            hardware.inventory_initialized = True
            hardware.last_inventory_scan_at = timezone.now()
            hardware.save(update_fields=[
                "inventory_initialized",
                "last_inventory_scan_at",
                "last_updated",
            ])

            if history_created:
                HardwareChangeHistory.objects.bulk_create(history_created)

    change_counts = {
        "added": sum(1 for item in history_created if item.change_type == "added"),
        "removed": sum(1 for item in history_created if item.change_type == "removed"),
        "modified": sum(1 for item in history_created if item.change_type == "modified"),
    }

    return Response(
        {
            "message": "Hardware configuration saved successfully",
            "agent": agent.hostname,
            "updated": not hardware_created,
            "inventory_complete": inventory_complete,
            "baseline_created": baseline_created,
            "changes_detected": len(history_created),
            "change_counts": change_counts,
            "batch_id": str(batch_id) if batch_id else None,
            "history_note": (
                "Complete scan saved and compared."
                if inventory_complete
                else "Legacy/partial scan accepted; component removal detection was not performed."
            ),
        },
        status=status.HTTP_200_OK
    )


@api_view(["GET"])
def hardware_change_history(request, agent_id):
    """Return paginated-by-limit hardware change history for one Agent."""

    try:
        agent = Agent.objects.get(agent_id=agent_id)
    except Agent.DoesNotExist:
        return Response(
            {"error": "Agent not found"},
            status=status.HTTP_404_NOT_FOUND
        )

    queryset = HardwareChangeHistory.objects.filter(
        agent=agent
    ).select_related("agent")

    component_type = request.query_params.get("component_type")
    change_type = request.query_params.get("change_type")

    valid_components = {choice[0] for choice in HardwareChangeHistory.COMPONENT_CHOICES}
    valid_changes = {choice[0] for choice in HardwareChangeHistory.CHANGE_CHOICES}

    if component_type:
        if component_type not in valid_components:
            return Response(
                {"error": "Invalid component_type", "allowed": sorted(valid_components)},
                status=status.HTTP_400_BAD_REQUEST
            )
        queryset = queryset.filter(component_type=component_type)

    if change_type:
        if change_type not in valid_changes:
            return Response(
                {"error": "Invalid change_type", "allowed": sorted(valid_changes)},
                status=status.HTTP_400_BAD_REQUEST
            )
        queryset = queryset.filter(change_type=change_type)

    try:
        limit = int(request.query_params.get("limit", 100))
    except (TypeError, ValueError):
        return Response(
            {"error": "limit must be an integer"},
            status=status.HTTP_400_BAD_REQUEST
        )

    limit = max(1, min(limit, 500))
    total = queryset.count()
    records = queryset[:limit]

    return Response(
        {
            "agent": agent.hostname,
            "agent_id": str(agent.agent_id),
            "total": total,
            "returned": len(records),
            "limit": limit,
            "results": HardwareChangeHistorySerializer(
                records, many=True
            ).data,
        },
        status=status.HTTP_200_OK
    )


# =====================================================
# SOFTWARE INVENTORY
# =====================================================

@api_view(["POST"])
def submit_software_inventory(request, agent_id):
    """
    Receive a complete installed-software snapshot from an Agent.

    Detects:
    - Newly installed software
    - Software version changes
    - Uninstalled software

    Incomplete snapshots are rejected to prevent false uninstall records.
    """

    try:
        agent = Agent.objects.get(agent_id=agent_id)

    except Agent.DoesNotExist:
        return Response(
            {"error": "Agent not found"},
            status=status.HTTP_404_NOT_FOUND
        )

    software_list = request.data.get("software")

    if not isinstance(software_list, list):
        return Response(
            {"error": "software must be a list"},
            status=status.HTTP_400_BAD_REQUEST
        )

    if len(software_list) > 1000:
        return Response(
            {"error": "Maximum 1000 software entries allowed"},
            status=status.HTTP_400_BAD_REQUEST
        )

    if request.data.get("is_complete") is not True:
        return Response(
            {"error": "A complete inventory snapshot is required"},
            status=status.HTTP_400_BAD_REQUEST
        )

    allowed_fields = {
        "software_key",
        "name",
        "version",
        "publisher",
        "install_date",
        "install_location",
        "architecture",
    }

    seen_keys = set()
    validated_items = []

    for item in software_list:

        if not isinstance(item, dict):
            return Response(
                {"error": "Invalid software entry"},
                status=status.HTTP_400_BAD_REQUEST
            )

        software_key = item.get("software_key")
        name = item.get("name")

        if not software_key or not name:
            return Response(
                {
                    "error": (
                        "software_key and name are required "
                        "for every software entry"
                    )
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        software_key = str(software_key).strip()
        name = str(name).strip()

        if not software_key or not name:
            return Response(
                {"error": "software_key and name cannot be empty"},
                status=status.HTTP_400_BAD_REQUEST
            )

        if len(software_key) > 500 or len(name) > 255:
            return Response(
                {"error": "Software key or name exceeds maximum length"},
                status=status.HTTP_400_BAD_REQUEST
            )

        if software_key in seen_keys:
            return Response(
                {
                    "error": (
                        f"Duplicate software_key: {software_key}"
                    )
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        seen_keys.add(software_key)

        item_data = {
            key: value
            for key, value in item.items()
            if key in allowed_fields
        }

        item_data["software_key"] = software_key
        item_data["name"] = name

        validated_items.append(item_data)

    installed_count = 0
    updated_count = 0
    uninstalled_count = 0

    with transaction.atomic():

        existing_items = {
            item.software_key: item
            for item in (
                InstalledSoftware.objects
                .select_for_update()
                .filter(agent=agent)
            )
        }

        for item_data in validated_items:

            software_key = item_data["software_key"]

            existing = existing_items.pop(
                software_key, None
            )

            if existing is None:

                event_at = timezone.now()
                installed_at = (
                    _software_install_datetime(item_data.get("install_date"))
                    or event_at
                )

                software = InstalledSoftware.objects.create(
                    agent=agent,
                    installed_at=installed_at,
                    **item_data
                )

                SoftwareHistory.objects.create(
                    agent=agent,
                    software_key=software.software_key,
                    name=software.name,
                    version=software.version,
                    action="installed",
                    detected_at=event_at,
                )

                installed_count += 1

            else:

                old_version = existing.version
                was_uninstalled = not existing.is_installed

                for key, value in item_data.items():
                    setattr(existing, key, value)

                existing.is_installed = True

                if was_uninstalled:
                    action = "installed"

                elif old_version != existing.version:
                    action = "updated"

                else:
                    action = None

                # Preserve the best available installation time for legacy rows.
                if existing.installed_at is None and not was_uninstalled:
                    existing.installed_at = existing.first_seen

                event_at = timezone.now() if action else None
                if action == "installed":
                    existing.installed_at = (
                        _software_install_datetime(item_data.get("install_date"))
                        or event_at
                    )
                    existing.uninstalled_at = None
                elif action == "updated":
                    existing.updated_at = event_at

                existing.save()

                if action:

                    SoftwareHistory.objects.create(
                        agent=agent,
                        software_key=existing.software_key,
                        name=existing.name,
                        version=existing.version,
                        action=action,
                        detected_at=event_at,
                    )

                    if action == "installed":
                        installed_count += 1
                    else:
                        updated_count += 1

        # Items missing from a complete snapshot are marked uninstalled.
        for software in existing_items.values():

            if software.is_installed:

                event_at = timezone.now()
                software.is_installed = False
                software.uninstalled_at = event_at
                software.save(update_fields=["is_installed", "uninstalled_at"])

                SoftwareHistory.objects.create(
                    agent=agent,
                    software_key=software.software_key,
                    name=software.name,
                    version=software.version,
                    action="uninstalled",
                    detected_at=event_at,
                )

                uninstalled_count += 1

    return Response(
        {
            "message": "Software inventory synchronized successfully",
            "agent": agent.hostname,
            "total_received": len(validated_items),
            "installed": installed_count,
            "updated": updated_count,
            "uninstalled": uninstalled_count
        },
        status=status.HTTP_200_OK
    )


@api_view(["GET"])
def software_change_history(request, agent_id):
    """Return install, update, and uninstall events recorded for an Agent."""
    try:
        agent = Agent.objects.get(agent_id=agent_id)
    except Agent.DoesNotExist:
        return Response(
            {"error": "Agent not found"},
            status=status.HTTP_404_NOT_FOUND
        )

    queryset = SoftwareHistory.objects.filter(agent=agent)
    action = request.query_params.get("action")
    valid_actions = {choice[0] for choice in SoftwareHistory.ACTION_CHOICES}
    if action:
        if action not in valid_actions:
            return Response(
                {"error": "Invalid action", "allowed": sorted(valid_actions)},
                status=status.HTTP_400_BAD_REQUEST
            )
        queryset = queryset.filter(action=action)

    try:
        limit = int(request.query_params.get("limit", 100))
    except (TypeError, ValueError):
        return Response(
            {"error": "limit must be an integer"},
            status=status.HTTP_400_BAD_REQUEST
        )
    if limit < 1 or limit > 500:
        return Response(
            {"error": "limit must be between 1 and 500"},
            status=status.HTTP_400_BAD_REQUEST
        )

    return Response(
        SoftwareHistorySerializer(queryset[:limit], many=True).data,
        status=status.HTTP_200_OK
    )
