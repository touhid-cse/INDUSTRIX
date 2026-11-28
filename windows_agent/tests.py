import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from windows_agent import agent2


class EventCollectionTests(unittest.TestCase):
    def test_builtin_allowlist_has_five_channels(self):
        self.assertEqual(len(agent2.EVENT_CHANNELS), 5)
        self.assertIn("System", agent2.EVENT_CHANNELS)
        self.assertIn(41, agent2.EVENT_CHANNELS["System"]["ids"])

    def test_collector_checks_channel_availability_and_defaults_raw_xml_off(self):
        bookmarks = {
            "System": {
                "record_id": 0,
                "initial_cutoff_utc": "2025-01-01T00:00:00+00:00",
                "initial_scan_complete": False,
            }
        }
        script = agent2.build_event_collection_script(
            bookmarks, {"System": {"ids": [41], "providers": []}}
        )
        self.assertIn("Get-WinEvent -ListLog $channel", script)
        self.assertIn("$providerGuid", script)
        self.assertIn("raw_xml_status", script)
        self.assertIn("$rawXmlEnabled = false", script)
        self.assertIn("$xmlByteCount -le 16384", script)


class AgentPayloadCoverageTests(unittest.TestCase):
    def test_service_reads_interactive_session_username(self):
        result = SimpleNamespace(returncode=0, stdout="CONTOSO\\alice\r\n", stderr="")
        with patch.object(agent2, "SERVICE_MODE", True), patch.object(
            agent2.subprocess, "run", return_value=result
        ):
            self.assertEqual(agent2.get_logged_in_username(), "CONTOSO\\alice")

    def test_logical_drive_filesystem_is_collected_and_sent(self):
        partition = SimpleNamespace(mountpoint="C:\\", fstype="NTFS")
        usage = SimpleNamespace(total=1000, used=400, free=600, percent=40.0)
        with patch.object(agent2.psutil, "disk_partitions", return_value=[partition]), patch.object(
            agent2.psutil, "disk_usage", return_value=usage
        ):
            metrics = agent2.collect_logical_drive_metrics()

        self.assertEqual(metrics[0]["filesystem"], "NTFS")
        response = SimpleNamespace(status_code=201)
        with patch.object(agent2, "collect_logical_drive_metrics", return_value=metrics), patch.object(
            agent2.HTTP, "post", return_value=response
        ) as post:
            agent2.send_drive_metrics("agent-id")
        self.assertEqual(post.call_args.kwargs["json"][0]["filesystem"], "NTFS")

    def test_inventory_software_monitoring_and_network_payloads_keep_collected_fields(self):
        hardware = {
            "inventory_complete": True,
            "processor_name": "Example CPU",
            "cpu_cores": 8,
            "total_ram_gb": 32,
            "ram_modules": [{"manufacturer": "RAM Co.", "capacity_gb": 32}],
            "physical_disks": [{"model": "Disk X", "size_gb": 512}],
            "gpus": [{"name": "GPU X", "driver_version": "1.0"}],
            "network_adapters": [{"name": "Adapter X", "mac_address": "00:11:22:33:44:55"}],
        }
        responses = [SimpleNamespace(status_code=201) for _ in range(6)]
        responses[1] = SimpleNamespace(
            status_code=200,
            json=lambda: {"added": 1, "updated": 0, "removed": 0},
        )
        with patch.object(agent2, "get_hardware_configuration", return_value=hardware), patch.object(
            agent2, "collect_installed_software", return_value=([{"name": "App X", "version": "2"}], True)
        ), patch.object(
            agent2, "get_system_information", return_value={
                "cpu_usage": 10, "ram_total": 32, "ram_used": 16, "ram_percent": 50,
                "disk_total": 500, "disk_used": 100, "disk_free": 400,
                "disk_percent": 20, "uptime": 600,
            }
        ), patch.object(
            agent2, "collect_top_processes", return_value=[{"pid": 4, "process_name": "proc.exe"}]
        ), patch.object(
            agent2, "collect_disk_io_metrics", return_value=[{"disk_name": "Disk X", "read_iops": 5}]
        ), patch.object(
            agent2, "get_network_information", return_value={
                "local_ip": "192.0.2.20", "mac_address": "00:11:22:33:44:55", "server_latency": 2.5
            }
        ), patch.object(agent2.HTTP, "post", side_effect=responses) as post:
            self.assertTrue(agent2.send_hardware_configuration("agent-id"))
            self.assertTrue(agent2.send_software_inventory("agent-id"))
            agent2.send_hardware_metrics("agent-id")
            agent2.send_process_metrics("agent-id")
            agent2.send_disk_io_metrics("agent-id")
            agent2.send_network_metrics("agent-id")

        payloads = [call.kwargs["json"] for call in post.call_args_list]
        self.assertEqual(payloads[0]["processor_name"], "Example CPU")
        self.assertEqual(payloads[0]["gpus"][0]["driver_version"], "1.0")
        self.assertEqual(payloads[1]["software"][0]["name"], "App X")
        self.assertEqual(payloads[2]["ram_percent"], 50)
        self.assertEqual(payloads[3][0]["process_name"], "proc.exe")
        self.assertEqual(payloads[4][0]["read_iops"], 5)
        self.assertEqual(payloads[5]["server_latency"], 2.5)


class SQLiteEventQueueTests(unittest.TestCase):
    def test_queue_persists_and_deduplicates(self):
        with tempfile.TemporaryDirectory() as directory:
            db_path = Path(directory) / "events.db"
            with patch.object(agent2, "get_event_database_file", return_value=db_path):
                agent2.initialize_event_database()
                event = {
                    "record_id": 8,
                    "event_timestamp": "2025-01-01T00:00:00+00:00",
                    "event_id": 41,
                }
                first = agent2.store_collected_events("System", [event], 8)
                duplicate = agent2.store_collected_events("System", [event], 8)
                batch = agent2.get_pending_event_batch()
                self.assertEqual(first, 1)
                self.assertEqual(duplicate, 0)
                self.assertEqual(batch[0][1], event)
                self.assertEqual(agent2.get_pending_event_count(), 1)

    def test_failed_upload_retains_batch_and_success_removes_it(self):
        with tempfile.TemporaryDirectory() as directory:
            db_path = Path(directory) / "events.db"
            with patch.object(agent2, "get_event_database_file", return_value=db_path):
                agent2.initialize_event_database()
                item = {"record_id": 2, "event_timestamp": "2025-01-01T00:00:00Z"}
                agent2.store_collected_events("System", [item], 2)
                failed = SimpleNamespace(status_code=503, text="offline")
                with patch.object(agent2.HTTP, "post", return_value=failed):
                    agent2.send_pending_windows_events("00000000-0000-0000-0000-000000000001")
                self.assertEqual(agent2.get_pending_event_count(), 1)
                success = SimpleNamespace(
                    status_code=201, text="", json=lambda: {"saved": 1, "duplicates": 0}
                )
                with patch.object(agent2.HTTP, "post", return_value=success):
                    agent2.send_pending_windows_events("00000000-0000-0000-0000-000000000001")
                self.assertEqual(agent2.get_pending_event_count(), 0)

