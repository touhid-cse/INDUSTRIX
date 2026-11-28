from rest_framework import serializers

from .models import (
    Agent,
    HardwareConfiguration,
    RAMModule,
    PhysicalDisk,
    GPU,
    NetworkAdapter,
    HardwareChangeHistory,
    InstalledSoftware,
    SoftwareHistory,
)


class AgentSerializer(serializers.ModelSerializer):
    username = serializers.CharField(required=False, allow_blank=True)

    class Meta:
        model = Agent

        fields = [
            "agent_id",
            "hardware_uuid",
            "hostname",
            "username",
            "os_version",
            "ip_address",
            "mac_address",
            "status",
            "last_seen",
            "created_at"
        ]

        read_only_fields = [
            "agent_id",
            "status",
            "last_seen",
            "created_at"
        ]


class RAMModuleSerializer(serializers.ModelSerializer):

    class Meta:
        model = RAMModule
        exclude = ["hardware"]


class PhysicalDiskSerializer(serializers.ModelSerializer):

    class Meta:
        model = PhysicalDisk
        exclude = ["hardware"]


class GPUSerializer(serializers.ModelSerializer):
    class Meta:
        model = GPU
        exclude = ["hardware"]


class NetworkAdapterSerializer(serializers.ModelSerializer):
    class Meta:
        model = NetworkAdapter
        exclude = ["hardware"]


class HardwareConfigurationSerializer(serializers.ModelSerializer):

    ram_modules = RAMModuleSerializer(many=True, required=False)
    physical_disks = PhysicalDiskSerializer(many=True, required=False)
    gpus = GPUSerializer(many=True, required=False)
    network_adapters = NetworkAdapterSerializer(many=True, required=False)

    class Meta:
        model = HardwareConfiguration
        exclude = ["agent"]
        read_only_fields = [
            "last_updated",
            "inventory_initialized",
            "last_inventory_scan_at",
        ]

    def create(self, validated_data):
        ram_data = validated_data.pop("ram_modules", None)
        disk_data = validated_data.pop("physical_disks", None)
        gpu_data = validated_data.pop("gpus", None)
        adapter_data = validated_data.pop("network_adapters", None)

        hardware = HardwareConfiguration.objects.create(**validated_data)

        if ram_data is not None:
            RAMModule.objects.bulk_create([
                RAMModule(hardware=hardware, **item)
                for item in ram_data
            ])

        if disk_data is not None:
            PhysicalDisk.objects.bulk_create([
                PhysicalDisk(hardware=hardware, **item)
                for item in disk_data
            ])

        if gpu_data is not None:
            GPU.objects.bulk_create([
                GPU(hardware=hardware, **item) for item in gpu_data
            ])

        if adapter_data is not None:
            NetworkAdapter.objects.bulk_create([
                NetworkAdapter(hardware=hardware, **item)
                for item in adapter_data
            ])

        return hardware

    def update(self, instance, validated_data):
        ram_data = validated_data.pop("ram_modules", None)
        disk_data = validated_data.pop("physical_disks", None)
        gpu_data = validated_data.pop("gpus", None)
        adapter_data = validated_data.pop("network_adapters", None)

        # Never allow an Agent payload to set server-side inventory metadata.
        validated_data.pop("inventory_initialized", None)
        validated_data.pop("last_inventory_scan_at", None)

        # Keep valid singleton fields from a partial scan, but do not let a
        # failed collector replace existing values with null/empty data.
        update_components = self.context.get("update_components", True)
        if not update_components:
            for field in (
                "processor_brand", "processor_name", "cpu_cores",
                "cpu_threads", "cpu_architecture", "cpu_max_frequency_ghz",
                "total_ram_gb", "os_architecture", "last_boot_time",
                "motherboard_manufacturer", "motherboard_model",
                "motherboard_product", "motherboard_serial_number",
                "bios_manufacturer", "bios_version", "bios_release_date",
            ):
                if validated_data.get(field) in (None, ""):
                    validated_data.pop(field, None)

        for key, value in validated_data.items():
            setattr(instance, key, value)

        instance.save()

        # Nested component rows are replaced only when the caller has
        # confirmed a complete hardware inventory scan. For older Agent
        # payloads, preserve component rows instead of risking false
        # removals after a partial PowerShell/CIM collection failure.
        if update_components and ram_data is not None:
            instance.ram_modules.all().delete()
            RAMModule.objects.bulk_create([
                RAMModule(hardware=instance, **item)
                for item in ram_data
            ])

        if update_components and disk_data is not None:
            instance.physical_disks.all().delete()
            PhysicalDisk.objects.bulk_create([
                PhysicalDisk(hardware=instance, **item)
                for item in disk_data
            ])

        if update_components and gpu_data is not None:
            instance.gpus.all().delete()
            GPU.objects.bulk_create([
                GPU(hardware=instance, **item) for item in gpu_data
            ])

        if update_components and adapter_data is not None:
            instance.network_adapters.all().delete()
            NetworkAdapter.objects.bulk_create([
                NetworkAdapter(hardware=instance, **item)
                for item in adapter_data
            ])

        return instance


class HardwareChangeHistorySerializer(serializers.ModelSerializer):
    agent_uuid = serializers.UUIDField(source="agent.agent_id", read_only=True)
    hostname = serializers.CharField(source="agent.hostname", read_only=True)

    class Meta:
        model = HardwareChangeHistory
        fields = [
            "id",
            "agent_uuid",
            "hostname",
            "batch_id",
            "component_type",
            "change_type",
            "component_identifier",
            "previous_value",
            "new_value",
            "source",
            "detected_at",
        ]
        read_only_fields = fields


class InstalledSoftwareSerializer(serializers.ModelSerializer):

    class Meta:
        model = InstalledSoftware
        exclude = ["agent", "first_seen", "last_seen"]


class SoftwareHistorySerializer(serializers.ModelSerializer):

    class Meta:
        model = SoftwareHistory
        exclude = ["agent"]
        read_only_fields = ["detected_at"]
