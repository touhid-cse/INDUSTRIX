from django.test import TestCase
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from agents.models import Agent
from monitoring.models import HardwareMetric, LogicalDriveMetric, DiskIOMetric, ProcessMetric
from network.models import NetworkMetric
from windows_events.models import WindowsEvent
from alerts.models import Alert


class EndpointDataPipelineTests(TestCase):
    def setUp(self):
        self.agent = Agent.objects.create(
            hostname="coverage-pc",
            username="coverage-user",
            os_version="Windows 11 test build",
            ip_address="192.0.2.15",
            mac_address="00:11:22:33:44:55",
        )
        self.api = APIClient()
        self.staff = get_user_model().objects.create_user(
            "coverage-staff", password="test-password", is_staff=True
        )

    def test_monitoring_and_network_api_records_render_with_database_timestamps(self):
        metric_response = self.api.post(
            reverse("submit-metrics", args=[self.agent.agent_id]),
            {
                "cpu_usage": 17.5,
                "ram_total": 16,
                "ram_used": 8,
                "ram_percent": 50,
                "disk_total": 512,
                "disk_used": 200,
                "disk_free": 312,
                "disk_percent": 39.1,
                "uptime": 900,
            },
            format="json",
        )
        drive_response = self.api.post(
            reverse("submit-drive-metrics", args=[self.agent.agent_id]),
            [{
                "drive_letter": "C:\\",
                "filesystem": "NTFS",
                "total_bytes": 500_000_000_000,
                "used_bytes": 200_000_000_000,
                "free_bytes": 300_000_000_000,
                "usage_percent": 40,
            }],
            format="json",
        )
        network_response = self.api.post(
            reverse("submit-network-metrics", args=[self.agent.agent_id]),
            {
                "local_ip": "192.0.2.15",
                "mac_address": "00:11:22:33:44:55",
                "server_latency": 4.5,
            },
            format="json",
        )
        disk_io_response = self.api.post(
            reverse("submit-disk-io-metrics", args=[self.agent.agent_id]),
            [{
                "disk_name": "PhysicalDrive0",
                "read_bytes_per_sec": 1024,
                "write_bytes_per_sec": 2048,
                "read_iops": 2,
                "write_iops": 3,
            }],
            format="json",
        )
        process_response = self.api.post(
            reverse("submit-process-metrics", args=[self.agent.agent_id]),
            [{
                "pid": 1234,
                "process_name": "example.exe",
                "cpu_percent": 4.5,
                "memory_percent": 2.0,
                "memory_bytes": 4096,
                "read_bytes": 100,
                "write_bytes": 200,
            }],
            format="json",
        )

        self.assertEqual(metric_response.status_code, 201, metric_response.data)
        self.assertEqual(drive_response.status_code, 201, drive_response.data)
        self.assertEqual(network_response.status_code, 201, network_response.data)
        self.assertEqual(disk_io_response.status_code, 201, disk_io_response.data)
        self.assertEqual(process_response.status_code, 201, process_response.data)
        metric = HardwareMetric.objects.get(agent=self.agent)
        drive = LogicalDriveMetric.objects.get(agent=self.agent)
        network = NetworkMetric.objects.get(agent=self.agent)
        disk_io = DiskIOMetric.objects.get(agent=self.agent)
        process = ProcessMetric.objects.get(agent=self.agent)
        self.assertEqual(metric.cpu_usage, 17.5)
        self.assertEqual(drive.filesystem, "NTFS")
        self.assertEqual(network.server_latency, 4.5)
        self.assertEqual(disk_io.read_iops, 2)
        self.assertEqual(process.process_name, "example.exe")
        self.assertIsNotNone(metric.recorded_at)

        self.api.force_login(self.staff)
        response = self.api.get(reverse("endpoint_details", args=[self.agent.agent_id]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "17.5%")
        self.assertContains(response, "NTFS")
        self.assertContains(response, "4.5 ms")
        self.assertContains(response, "PhysicalDrive0")
        self.assertContains(response, "example.exe")
        self.assertContains(response, timezone.localtime(metric.recorded_at).strftime("%d %b %Y"))

    def test_endpoint_shows_inventory_software_and_event_data_after_api_persistence(self):
        hardware_payload = {
            "inventory_complete": True,
            "processor_brand": "Example CPU Co.",
            "processor_name": "Example Processor 8-Core",
            "cpu_cores": 8,
            "cpu_threads": 16,
            "cpu_architecture": "AMD64",
            "cpu_max_frequency_ghz": 4.2,
            "total_ram_gb": 32,
            "os_architecture": "64-bit",
            "last_boot_time": timezone.now().isoformat(),
            "motherboard_manufacturer": "Example Board Co.",
            "motherboard_model": "Model-X",
            "motherboard_product": "Product-X",
            "motherboard_serial_number": "BOARD-SERIAL",
            "bios_manufacturer": "Firmware Co.",
            "bios_version": "1.2.3",
            "bios_release_date": "2025-01-01",
            "ram_modules": [{
                "manufacturer": "RAM Co.", "capacity_gb": 32,
                "ram_type": "DDR5", "speed_mhz": 5600,
                "configured_speed_mhz": 5200, "slot_locator": "DIMM 1",
            }],
            "physical_disks": [],
            "gpus": [],
            "network_adapters": [],
        }
        hardware_response = self.api.post(
            reverse("submit-hardware-configuration", args=[self.agent.agent_id]),
            hardware_payload,
            format="json",
        )
        software_response = self.api.post(
            reverse("submit-software-inventory", args=[self.agent.agent_id]),
            {
                "is_complete": True,
                "software": [{
                    "software_key": "registry\\example-app",
                    "name": "Example App",
                    "version": "2.4",
                    "publisher": "Example Publisher",
                    "architecture": "x64",
                    "install_date": "20250101",
                    "install_location": "C:\\Apps\\Example",
                }],
            },
            format="json",
        )
        event_response = self.api.post(
            reverse("submit-windows-events", args=[self.agent.agent_id]),
            [{
                "channel": "System",
                "provider": "Microsoft-Windows-Kernel-Power",
                "provider_guid": "{11111111-1111-1111-1111-111111111111}",
                "event_id": 41,
                "level": "critical",
                "source_level": 1,
                "message": "Unexpected restart using do-not-display",
                "event_timestamp": timezone.now().isoformat(),
                "record_id": 9001,
                "event_data": {"BugcheckCode": "0", "AccessToken": "do-not-display"},
                "source_metadata": {"collector": "System"},
            }],
            format="json",
        )

        self.assertEqual(hardware_response.status_code, 200, hardware_response.data)
        self.assertEqual(software_response.status_code, 200, software_response.data)
        self.assertEqual(event_response.status_code, 201, event_response.data)
        self.assertEqual(WindowsEvent.objects.get(agent=self.agent).event_data, {"BugcheckCode": "0"})
        self.assertEqual(
            WindowsEvent.objects.get(agent=self.agent).message,
            "Unexpected restart using [REDACTED]",
        )

        self.api.force_login(self.staff)
        response = self.api.get(reverse("endpoint_details", args=[self.agent.agent_id]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Example Processor 8-Core")
        self.assertContains(response, "DIMM 1")
        self.assertContains(response, "Example App")
        self.assertContains(response, "Windows reported a restart")
        self.assertContains(response, "Unavailable")
        self.assertNotContains(response, "do-not-display")

    def test_endpoint_detail_is_staff_only(self):
        self.api.force_login(get_user_model().objects.create_user("regular-user"))
        response = self.api.get(reverse("endpoint_details", args=[self.agent.agent_id]))
        self.assertEqual(response.status_code, 403)

    def test_endpoint_list_search_and_pagination_are_server_side(self):
        Agent.objects.bulk_create([
            Agent(
                hostname=f"coverage-node-{index:02d}",
                username="operator",
                os_version="Windows test",
            )
            for index in range(55)
        ])
        self.api.force_login(self.staff)
        response = self.api.get(reverse("dashboard-home"), {
            "q": "coverage-node-",
            "sort": "hostname",
            "page": "2",
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["agent_page"].paginator.count, 55)
        self.assertEqual(len(response.context["latest_agents"]), 5)
        self.assertContains(response, "coverage-node-54")

    def test_dashboard_has_consistent_kpis_and_the_required_twelve_columns(self):
        self.agent.status = "online"
        self.agent.save(update_fields=["status"])
        inactive = Agent.objects.create(
            hostname="inactive-node", username="operator", os_version="Windows-10",
            is_inactive=True,
        )
        self.api.force_login(self.staff)

        response = self.api.get(reverse("dashboard-home"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["total_agents"], 1)
        self.assertEqual(response.context["online_agents"], 1)
        self.assertEqual(response.context["offline_agents"], 0)
        self.assertEqual(response.context["inactive_agents"], 1)
        html = response.content.decode()
        headers = [
            "Hostname", "Logged-in User", "Windows Version", "Domain Hierarchy",
            "IP Address", "CPU Usage", "RAM Usage", "Disk Usage",
            "Network Latency", "Status", "Last Downtime", "Alerts",
        ]
        positions = [html.index(label, html.index('<table')) for label in headers]
        self.assertEqual(positions, sorted(positions))

        response = self.api.get(reverse("dashboard-home"), {"status": "inactive"})
        self.assertEqual([agent.agent_id for agent in response.context["latest_agents"]], [inactive.agent_id])

    def test_batched_live_endpoint_returns_latest_metrics_alerts_and_stale_context(self):
        self.api.force_login(self.staff)
        HardwareMetric.objects.create(
            agent=self.agent, cpu_usage=23, ram_percent=61,
        )
        LogicalDriveMetric.objects.create(
            agent=self.agent, drive_letter="C:", usage_percent=72,
        )
        NetworkMetric.objects.create(agent=self.agent, server_latency=11.5)
        Alert.objects.create(
            agent=self.agent, title="Disk warning", message="Disk is busy", severity="warning",
        )

        response = self.api.get(reverse("endpoints_live_data"), {"ids": str(self.agent.agent_id)})

        self.assertEqual(response.status_code, 200)
        metrics = response.json()["metrics"][str(self.agent.agent_id)]
        self.assertEqual(metrics["cpu"], 23)
        self.assertEqual(metrics["ram"], 61)
        self.assertEqual(metrics["disk"], 72)
        self.assertEqual(metrics["latency"], 11.5)
        self.assertFalse(metrics["metric_stale"])
        self.assertEqual(response.json()["counts"]["total"], 1)

    def test_dashboard_table_server_filters_windows_and_sorts_metric_fields(self):
        HardwareMetric.objects.create(agent=self.agent, cpu_usage=15, ram_percent=30)
        self.agent.os_version = "Windows-10-10.0"
        self.agent.save(update_fields=["os_version"])
        self.api.force_login(self.staff)

        response = self.api.get(reverse("dashboard-home"), {"windows": "win10", "sort": "cpu"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["agent_page"].paginator.count, 1)
        self.assertEqual(response.context["sort"], "cpu")
        self.assertContains(response, "15%")

