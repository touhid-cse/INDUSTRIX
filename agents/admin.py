
from django.contrib import admin
from django import forms
from django.core.exceptions import ValidationError

from .models import (
    Organization,
    Domain,
    OrganizationalUnit,
    Agent,
    AgentDowntime,
    HardwareConfiguration,
    RAMModule,
    PhysicalDisk,
    GPU,
    NetworkAdapter,
    InactivePolicy,
    InstalledSoftware,
    SoftwareHistory,
    HardwareChangeHistory,
)


# =====================================================
# ORGANIZATION
# =====================================================

@admin.register(Organization)
class OrganizationAdmin(admin.ModelAdmin):
    list_display = ("name", "is_active", "created_at", "updated_at")
    search_fields = ("name", "description")
    list_filter = ("is_active",)
    readonly_fields = ("created_at", "updated_at")
    ordering = ("name",)


# =====================================================
# DOMAIN
# =====================================================

@admin.register(Domain)
class DomainAdmin(admin.ModelAdmin):
    list_display = ("name", "organization", "is_active", "created_at")
    search_fields = ("name", "organization__name")
    list_filter = ("is_active", "organization")
    readonly_fields = ("created_at", "updated_at")
    list_select_related = ("organization",)
    ordering = ("organization__name", "name")


# =====================================================
# ORGANIZATIONAL UNIT
# =====================================================

class OrganizationalUnitAdminForm(forms.ModelForm):
    class Meta:
        model = OrganizationalUnit
        fields = "__all__"

    def clean(self):
        cleaned_data = super().clean()

        domain = cleaned_data.get("domain")
        parent = cleaned_data.get("parent")

        if parent and domain and parent.domain_id != domain.id:
            self.add_error(
                "parent",
                "Parent OU must belong to the same Domain."
            )

        if parent and self.instance.pk:
            if parent.pk == self.instance.pk:
                self.add_error(
                    "parent",
                    "An OU cannot be its own parent."
                )

        return cleaned_data


@admin.register(OrganizationalUnit)
class OrganizationalUnitAdmin(admin.ModelAdmin):
    form = OrganizationalUnitAdminForm

    list_display = (
        "name",
        "get_parent",
        "domain",
        "get_organization",
        "get_child_count",
        "get_agent_count",
        "is_active",
        "created_at",
    )

    search_fields = (
        "name",
        "domain__name",
        "domain__organization__name",
    )

    list_filter = (
        "is_active",
        "domain",
        "domain__organization",
    )

    readonly_fields = ("created_at", "updated_at")

    list_select_related = (
        "domain",
        "domain__organization",
        "parent",
    )

    ordering = ("domain__name", "name")

    @admin.display(description="Parent OU")
    def get_parent(self, obj):
        return obj.parent.name if obj.parent else "Root OU"

    @admin.display(description="Organization")
    def get_organization(self, obj):
        return obj.domain.organization

    @admin.display(description="Child OUs")
    def get_child_count(self, obj):
        return obj.children.count()

    @admin.display(description="Agents")
    def get_agent_count(self, obj):
        return obj.agents.count()

    def get_form(self, request, obj=None, **kwargs):
        form = super().get_form(request, obj, **kwargs)

        if obj and "parent" in form.base_fields:
            form.base_fields["parent"].queryset = (
                OrganizationalUnit.objects
                .filter(domain=obj.domain)
                .exclude(pk=obj.pk)
                .order_by("name")
            )

        return form

    def delete_model(self, request, obj):
        if obj.agents.exists():
            raise ValidationError(
                "Cannot delete OU containing assigned agents."
            )

        if obj.children.exists():
            raise ValidationError(
                "Cannot delete OU containing child OUs."
            )

        super().delete_model(request, obj)

    def delete_queryset(self, request, queryset):
        queryset = queryset.distinct()

        if queryset.filter(agents__isnull=False).exists():
            raise ValidationError(
                "Cannot delete selected OUs containing agents."
            )

        if queryset.filter(children__isnull=False).exists():
            raise ValidationError(
                "Cannot delete selected OUs containing child OUs."
            )

        super().delete_queryset(request, queryset)


# =====================================================
# AGENT
# =====================================================

@admin.register(Agent)
class AgentAdmin(admin.ModelAdmin):
    list_display = (
        "hostname",
        "username",
        "ip_address",
        "mac_address",
        "status",
        "management_status",
        "organizational_unit",
        "is_inactive",
        "last_seen",
    )

    search_fields = (
        "hostname",
        "username",
        "ip_address",
        "mac_address",
        "agent_id",
        "hardware_uuid",
    )

    list_filter = (
        "status",
        "management_status",
        "is_inactive",
        "inactive_dismissed",
        "organizational_unit__domain__organization",
        "organizational_unit__domain",
        "organizational_unit",
        "os_version",
    )

    readonly_fields = (
        "agent_id",
        "hardware_uuid",
        "created_at",
        "last_seen",
    )

    list_select_related = (
        "organizational_unit",
        "organizational_unit__domain",
        "organizational_unit__domain__organization",
    )

    ordering = ("hostname",)
    list_per_page = 50

    def get_deleted_objects(self, objs, request):
        deleted, model_count, perms_needed, protected = super().get_deleted_objects(
            objs, request
        )
        if any(agent.windows_events.exists() for agent in objs):
            protected.append(
                "Windows Event history is retained; disable or retire this Agent instead of deleting it."
            )
        return deleted, model_count, perms_needed, protected


# =====================================================
# AGENT DOWNTIME
# =====================================================

@admin.register(AgentDowntime)
class AgentDowntimeAdmin(admin.ModelAdmin):
    list_display = (
        "agent",
        "offline_since",
        "online_again_at",
        "duration_seconds",
        "is_resolved",
    )

    list_filter = ("is_resolved", "offline_since")
    search_fields = ("agent__hostname", "agent__agent_id")
    readonly_fields = ("created_at",)
    list_select_related = ("agent",)
    date_hierarchy = "offline_since"
    ordering = ("-offline_since",)


# =====================================================
# HARDWARE CONFIGURATION
# =====================================================

class RAMModuleInline(admin.TabularInline):
    model = RAMModule
    extra = 0


class PhysicalDiskInline(admin.TabularInline):
    model = PhysicalDisk
    extra = 0


class GPUInline(admin.TabularInline):
    model = GPU
    extra = 0


class NetworkAdapterInline(admin.TabularInline):
    model = NetworkAdapter
    extra = 0


@admin.register(HardwareConfiguration)
class HardwareConfigurationAdmin(admin.ModelAdmin):
    list_display = (
        "agent",
        "processor_name",
        "cpu_cores",
        "cpu_threads",
        "total_ram_gb",
        "motherboard_model",
        "bios_version",
        "os_architecture",
        "last_updated",
    )

    search_fields = (
        "agent__hostname",
        "processor_name",
        "processor_brand",
        "motherboard_manufacturer",
        "motherboard_model",
        "bios_version",
    )

    readonly_fields = ("last_updated",)
    list_select_related = ("agent",)

    inlines = (
        RAMModuleInline,
        PhysicalDiskInline,
        GPUInline,
        NetworkAdapterInline,
    )



# =====================================================
# HARDWARE HISTORY TRACK
# =====================================================


@admin.register(HardwareChangeHistory)
class HardwareChangeHistoryAdmin(admin.ModelAdmin):

    list_display = (
        "agent",
        "component_type",
        "change_type",
        "component_identifier",
        "detected_at",
    )

    list_filter = (
        "component_type",
        "change_type",
        "source",
    )

    search_fields = (
        "agent__hostname",
        "component_identifier",
    )

    readonly_fields = (
        "agent",
        "batch_id",
        "component_type",
        "change_type",
        "component_identifier",
        "previous_value",
        "new_value",
        "source",
        "detected_at",
    )

    date_hierarchy = "detected_at"



# =====================================================
# INSTALLED SOFTWARE
# =====================================================

@admin.register(InstalledSoftware)
class InstalledSoftwareAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "version",
        "publisher",
        "agent",
        "is_installed",
        "installed_at",
        "uninstalled_at",
        "updated_at",
        "last_seen",
    )

    search_fields = (
        "name",
        "version",
        "publisher",
        "agent__hostname",
        "software_key",
    )

    list_filter = (
        "is_installed",
        "architecture",
        "agent",
    )

    readonly_fields = (
        "first_seen",
        "last_seen",
        "installed_at",
        "uninstalled_at",
        "updated_at",
    )

    list_select_related = ("agent",)
    ordering = ("name",)
    list_per_page = 50


# =====================================================
# SOFTWARE HISTORY
# =====================================================

@admin.register(SoftwareHistory)
class SoftwareHistoryAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "version",
        "agent",
        "action",
        "detected_at",
    )

    search_fields = (
        "name",
        "version",
        "agent__hostname",
        "software_key",
    )

    list_filter = (
        "action",
        "detected_at",
        "agent",
    )

    readonly_fields = (
        "agent",
        "software_key",
        "name",
        "version",
        "action",
        "detected_at",
    )

    list_select_related = ("agent",)
    date_hierarchy = "detected_at"
    ordering = ("-detected_at",)
    list_per_page = 50


# =====================================================
# INACTIVE POLICY
# =====================================================

@admin.register(InactivePolicy)
class InactivePolicyAdmin(admin.ModelAdmin):
    list_display = ("enabled", "offline_days", "updated_at")
    readonly_fields = ("updated_at",)
