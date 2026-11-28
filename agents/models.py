import uuid

from django.conf import settings
from django.db import models
from django.core.exceptions import ValidationError


# =====================================================
# ORGANIZATION MANAGEMENT
# =====================================================

class Organization(models.Model):

    name = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["name"],
                name="unique_organization_name"
            )
        ]

    def __str__(self):
        return self.name


# =====================================================
# DOMAIN MANAGEMENT
# =====================================================

class Domain(models.Model):

    organization = models.ForeignKey(
        Organization,
        on_delete=models.PROTECT,
        related_name="domains"
    )

    name = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "name"],
                name="unique_domain_per_organization"
            )
        ]

    def __str__(self):
        return f"{self.organization.name} - {self.name}"


# =====================================================
# ORGANIZATIONAL UNIT MANAGEMENT
# =====================================================

class OrganizationalUnit(models.Model):

    domain = models.ForeignKey(
        Domain,
        on_delete=models.PROTECT,
        related_name="organizational_units"
    )

    parent = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="children"
    )

    name = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["domain", "name"],
                name="unique_ou_per_domain"
            )
        ]

    def clean(self):
        super().clean()

        if not self.parent_id:
            return

        if self.parent.domain_id != self.domain_id:
            raise ValidationError({
                "parent": "Parent OU must belong to the same Domain."
            })

        # Only one OU + one Sub-OU level is allowed.
        if self.parent.parent_id is not None:
            raise ValidationError({
                "parent": "Maximum hierarchy is OU > Sub-OU."
            })

        ancestor = self.parent

        while ancestor is not None:
            if self.pk and ancestor.pk == self.pk:
                raise ValidationError({
                    "parent": "Circular OU hierarchy is not allowed."
                })

            ancestor = ancestor.parent

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.domain.name} - {self.name}"


# =====================================================
# AGENT MANAGEMENT
# =====================================================

class Agent(models.Model):

    STATUS_CHOICES = [
        ("online", "Online"),
        ("offline", "Offline"),
    ]

    MANAGEMENT_CHOICES = [
        ("active", "Active"),
        ("temporary_stopped", "Temporarily Stopped"),
        ("disabled", "Permanently Disabled"),
    ]

    # Server-generated permanent identity
    agent_id = models.UUIDField(
        default=uuid.uuid4,
        unique=True,
        editable=False
    )

    # Hardware identity collected from Windows SMBIOS
    # Nullable to preserve existing Agent records.
    hardware_uuid = models.UUIDField(
        unique=True,
        null=True,
        blank=True,
        db_index=True
    )

    hostname = models.CharField(max_length=255)
    username = models.CharField(max_length=150)
    os_version = models.CharField(max_length=255)

    ip_address = models.GenericIPAddressField(
        null=True,
        blank=True
    )

    management_status = models.CharField(
        max_length=25,
        choices=MANAGEMENT_CHOICES,
        default="active"
    )

    # Organization hierarchy
    organizational_unit = models.ForeignKey(
        OrganizationalUnit,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="agents"
    )

    is_inactive = models.BooleanField(default=False)
    inactive_dismissed = models.BooleanField(default=False)

    mac_address = models.CharField(
        max_length=50,
        blank=True
    )

    status = models.CharField(
        max_length=10,
        choices=STATUS_CHOICES,
        default="offline"
    )

    last_seen = models.DateTimeField(
        null=True,
        blank=True
    )

    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.hostname


# =====================================================
# AGENT DOWNTIME
# =====================================================

class AgentDowntime(models.Model):

    agent = models.ForeignKey(
        Agent,
        on_delete=models.CASCADE,
        related_name="downtime_records"
    )

    offline_since = models.DateTimeField()

    online_again_at = models.DateTimeField(
        null=True,
        blank=True
    )

    duration_seconds = models.PositiveIntegerField(
        null=True,
        blank=True
    )

    is_resolved = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.agent.hostname} - {self.offline_since}"


# =====================================================
# INACTIVE POLICY
# =====================================================

class InactivePolicy(models.Model):

    enabled = models.BooleanField(default=True)
    offline_days = models.PositiveIntegerField(default=7)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Inactive Policy - {self.offline_days} days"


# =====================================================
# HARDWARE CONFIGURATION (CURRENT INVENTORY)
# =====================================================

class HardwareConfiguration(models.Model):

    agent = models.OneToOneField(
        Agent,
        on_delete=models.CASCADE,
        related_name="hardware"
    )

    processor_brand = models.CharField(max_length=100, blank=True)
    processor_name = models.CharField(max_length=255, blank=True)

    cpu_cores = models.PositiveSmallIntegerField(
        null=True,
        blank=True
    )

    cpu_threads = models.PositiveSmallIntegerField(
        null=True,
        blank=True
    )

    cpu_architecture = models.CharField(max_length=50, blank=True)

    cpu_max_frequency_ghz = models.FloatField(
        null=True,
        blank=True
    )

    motherboard_manufacturer = models.CharField(max_length=150, blank=True)
    motherboard_model = models.CharField(max_length=255, blank=True)
    motherboard_product = models.CharField(max_length=255, blank=True)
    motherboard_serial_number = models.CharField(max_length=150, blank=True)

    bios_manufacturer = models.CharField(max_length=150, blank=True)
    bios_version = models.CharField(max_length=255, blank=True)
    bios_release_date = models.CharField(max_length=50, blank=True)

    total_ram_gb = models.FloatField(null=True, blank=True)
    os_architecture = models.CharField(max_length=50, blank=True)
    last_boot_time = models.DateTimeField(null=True, blank=True)
    last_updated = models.DateTimeField(auto_now=True)

    # Set True only after the Agent submits a confirmed complete inventory.
    # Existing records stay False after migration and become a baseline on
    # their first complete inventory; this prevents false change records.
    inventory_initialized = models.BooleanField(default=False)
    last_inventory_scan_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"{self.agent.hostname} - Hardware"


# =====================================================
# RAM MODULE (CURRENT INVENTORY)
# =====================================================

class RAMModule(models.Model):

    hardware = models.ForeignKey(
        HardwareConfiguration,
        on_delete=models.CASCADE,
        related_name="ram_modules"
    )

    manufacturer = models.CharField(max_length=100, blank=True)
    capacity_gb = models.FloatField(null=True, blank=True)
    ram_type = models.CharField(max_length=20, blank=True)

    speed_mhz = models.PositiveIntegerField(
        null=True,
        blank=True
    )

    configured_speed_mhz = models.PositiveIntegerField(
        null=True,
        blank=True
    )

    # Stable identifiers; optional for backward compatibility with old Agents.
    serial_number = models.CharField(max_length=100, blank=True)
    part_number = models.CharField(max_length=100, blank=True)
    slot_locator = models.CharField(max_length=100, blank=True)

    def __str__(self):
        return (
            f"{self.manufacturer} - "
            f"{self.ram_type} - {self.capacity_gb}GB"
        )


# =====================================================
# PHYSICAL DISK (CURRENT INVENTORY)
# =====================================================

class PhysicalDisk(models.Model):

    hardware = models.ForeignKey(
        HardwareConfiguration,
        on_delete=models.CASCADE,
        related_name="physical_disks"
    )

    model = models.CharField(max_length=255, blank=True)
    manufacturer = models.CharField(max_length=100, blank=True)
    size_gb = models.FloatField(null=True, blank=True)
    media_type = models.CharField(max_length=30, blank=True)
    health_status = models.CharField(max_length=50, blank=True)
    operational_status = models.CharField(max_length=100, blank=True)

    # Stable identifiers; optional for backward compatibility with old Agents.
    serial_number = models.CharField(max_length=150, blank=True)
    unique_id = models.CharField(max_length=255, blank=True)
    firmware_version = models.CharField(max_length=100, blank=True)
    bus_type = models.CharField(max_length=50, blank=True)

    def __str__(self):
        return f"{self.model} - {self.media_type}"


class GPU(models.Model):
    """A physical or integrated graphics adapter in the current inventory."""

    hardware = models.ForeignKey(
        HardwareConfiguration,
        on_delete=models.CASCADE,
        related_name="gpus",
    )
    name = models.CharField(max_length=255, blank=True)
    manufacturer = models.CharField(max_length=150, blank=True)
    video_processor = models.CharField(max_length=255, blank=True)
    memory_gb = models.FloatField(null=True, blank=True)
    driver_version = models.CharField(max_length=100, blank=True)
    driver_date = models.CharField(max_length=50, blank=True)
    pnp_device_id = models.CharField(max_length=500, blank=True)

    def __str__(self):
        return self.name or f"GPU {self.pk}"


class NetworkAdapter(models.Model):
    """Physical network adapter inventory, separate from NetworkMetric."""

    hardware = models.ForeignKey(
        HardwareConfiguration,
        on_delete=models.CASCADE,
        related_name="network_adapters",
    )
    name = models.CharField(max_length=255, blank=True)
    manufacturer = models.CharField(max_length=150, blank=True)
    mac_address = models.CharField(max_length=50, blank=True)
    adapter_type = models.CharField(max_length=100, blank=True)
    speed_mbps = models.BigIntegerField(null=True, blank=True)
    pnp_device_id = models.CharField(max_length=500, blank=True)

    def __str__(self):
        return self.name or f"Network adapter {self.pk}"


# =====================================================
# HARDWARE CHANGE HISTORY
# Stores detected changes; does not replace current inventory.
# =====================================================

class HardwareChangeHistory(models.Model):

    COMPONENT_CHOICES = [
        ("cpu", "CPU / Processor"),
        ("ram", "RAM Module"),
        ("disk", "Physical Disk"),
        ("gpu", "GPU"),
        ("motherboard", "Motherboard"),
        ("network_adapter", "Network Adapter"),
        ("bios", "BIOS / Firmware"),
        ("other", "Other Component"),
    ]

    CHANGE_CHOICES = [
        ("added", "Added"),
        ("removed", "Removed"),
        ("modified", "Modified"),
    ]

    SOURCE_CHOICES = [
        ("inventory_scan", "Hardware Inventory Scan"),
        ("manual", "Manual Record"),
    ]

    agent = models.ForeignKey(
        Agent,
        on_delete=models.CASCADE,
        related_name="hardware_change_history"
    )

    # Groups all detected changes from one inventory submission.
    batch_id = models.UUIDField(default=uuid.uuid4, db_index=True)

    component_type = models.CharField(
        max_length=30,
        choices=COMPONENT_CHOICES,
        db_index=True
    )

    change_type = models.CharField(
        max_length=20,
        choices=CHANGE_CHOICES,
        db_index=True
    )

    # Serial number / Unique ID / slot / deterministic fallback identifier.
    component_identifier = models.CharField(max_length=255, blank=True)

    previous_value = models.JSONField(default=dict, blank=True)
    new_value = models.JSONField(default=dict, blank=True)

    source = models.CharField(
        max_length=30,
        choices=SOURCE_CHOICES,
        default="inventory_scan"
    )

    detected_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-detected_at", "-id"]
        indexes = [
            models.Index(
                fields=["agent", "-detected_at"],
                name="hwchange_agent_time_idx"
            ),
            models.Index(
                fields=["agent", "component_type", "-detected_at"],
                name="hwchange_agent_comp_idx"
            ),
        ]

    def __str__(self):
        return (
            f"{self.agent.hostname} - {self.component_type} "
            f"{self.change_type} - {self.detected_at}"
        )


# =====================================================
# SOFTWARE INVENTORY
# =====================================================

class InstalledSoftware(models.Model):

    agent = models.ForeignKey(
        Agent,
        on_delete=models.CASCADE,
        related_name="installed_software"
    )

    # Stable identifier from Windows Registry uninstall key
    software_key = models.CharField(max_length=500)

    name = models.CharField(max_length=255)
    version = models.CharField(max_length=100, blank=True)
    publisher = models.CharField(max_length=255, blank=True)
    install_date = models.CharField(max_length=50, blank=True)
    install_location = models.TextField(blank=True)
    architecture = models.CharField(max_length=30, blank=True)

    is_installed = models.BooleanField(default=True)
    installed_at = models.DateTimeField(null=True, blank=True)
    uninstalled_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(null=True, blank=True)
    first_seen = models.DateTimeField(auto_now_add=True)
    last_seen = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["agent", "software_key"],
                name="unique_software_per_agent"
            )
        ]
        indexes = [
            models.Index(fields=["agent", "is_installed"]),
        ]

    def __str__(self):
        return f"{self.agent.hostname} - {self.name}"


# =====================================================
# SOFTWARE INVENTORY HISTORY
# =====================================================

class SoftwareHistory(models.Model):

    ACTION_CHOICES = [
        ("installed", "Installed"),
        ("updated", "Updated"),
        ("uninstalled", "Uninstalled"),
    ]

    agent = models.ForeignKey(
        Agent,
        on_delete=models.CASCADE,
        related_name="software_history"
    )

    software_key = models.CharField(max_length=500)
    name = models.CharField(max_length=255)
    version = models.CharField(max_length=100, blank=True)

    action = models.CharField(
        max_length=20,
        choices=ACTION_CHOICES
    )

    detected_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-detected_at"]
        indexes = [
            models.Index(fields=["agent", "-detected_at"]),
        ]

    def __str__(self):
        return f"{self.name} - {self.action}"
