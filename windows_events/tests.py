from datetime import datetime, timezone as dt_timezone
from unittest.mock import patch

from django.db.models.deletion import ProtectedError
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from agents.models import Agent
from windows_events.classification import classify_event
from windows_events.models import WindowsEvent


class WindowsEventModelTests(TestCase):
    def setUp(self):
        self.agent = Agent.objects.create(hostname="test-pc", username="tester", os_version="Windows")

    def event(self, **kwargs):
        values = dict(
            agent=self.agent, channel="System", provider="Unknown", event_id=9876,
            event_timestamp=datetime(2025, 1, 1, tzinfo=dt_timezone.utc),
            record_id=20,
        )
        values.update(kwargs)
        return WindowsEvent.objects.create(**values)

    def test_safe_defaults_and_nullable_source_fields(self):
        event = self.event()
        self.assertEqual(event.category, "Other")
        self.assertEqual(event.classification_status, "unclassified")
        self.assertIsNone(event.normalized_severity)
        self.assertEqual(event.parsed_data, {})
        self.assertIsNone(event.source_level)
        self.assertIsNone(event.provider_guid)
        self.assertIsNone(event.raw_event_xml)

    def test_existing_identity_constraint_is_retained(self):
        self.event()
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self.event()

    def test_agent_delete_is_protected(self):
        self.event()
        with self.assertRaises(ProtectedError):
            self.agent.delete()

    def test_json_fields_round_trip(self):
        event = self.event(event_data={"disk": "0"}, source_metadata={"version": 1}, parsed_data={"device": "x"})
        event.refresh_from_db()
        self.assertEqual(event.event_data["disk"], "0")
        self.assertEqual(event.source_metadata["version"], 1)
        self.assertEqual(event.parsed_data["device"], "x")


class WindowsEventClassificationTests(TestCase):
    def test_verified_tuple_matches(self):
        result = classify_event({"channel": "System", "provider": "Microsoft-Windows-Kernel-Power", "event_id": 41})
        self.assertEqual(result["classification_status"], "classified")
        self.assertEqual(result["event_type"], "unclean_restart")
        self.assertIsNone(result["normalized_severity"])
        self.assertTrue(result["classification_rule_id"])

    def test_same_id_other_provider_or_channel_is_unclassified(self):
        for channel, provider in (("System", "VendorProvider"), ("Application", "Microsoft-Windows-Kernel-Power")):
            result = classify_event({"channel": channel, "provider": provider, "event_id": 41})
            self.assertEqual(result["classification_status"], "unclassified")
            self.assertEqual(result["category"], "Other")

    def test_unknown_id_is_unclassified(self):
        self.assertEqual(classify_event({"channel": "System", "provider": "EventLog", "event_id": 99999})["classification_status"], "unclassified")

    def test_missing_provider_with_known_channel_and_id_is_ambiguous(self):
        result = classify_event({"channel": "System", "event_id": 41})
        self.assertEqual(result["classification_status"], "ambiguous")

    def test_optional_payload_condition_and_rule_version(self):
        rule = {
            "id": "test.condition", "version": "7", "channel": "Test",
            "provider": "TestProvider", "event_id": 9,
            "conditions": {"kind": "expected"},
            "result": {
                "category": "System", "subcategory": "test", "event_type": "conditioned",
                "normalized_severity": None, "summary": "Matched", "parsed_data": {},
            },
        }
        with patch("windows_events.classification.RULES", (rule,)):
            missing = classify_event({"channel": "Test", "provider": "TestProvider", "event_id": 9})
            matched = classify_event({"channel": "Test", "provider": "TestProvider", "event_id": 9, "event_data": {"kind": "expected"}})
        self.assertEqual(missing["classification_status"], "ambiguous")
        self.assertEqual(matched["classification_version"], "7")


class WindowsEventAPITests(TestCase):
    def setUp(self):
        self.agent = Agent.objects.create(hostname="api-pc", username="tester", os_version="Windows")
        self.client = APIClient()
        self.url = reverse("submit-windows-events", args=[self.agent.agent_id])

    def payload(self):
        return {
            "channel": "System", "provider": "Microsoft-Windows-Kernel-Power",
            "event_id": 41, "level": "critical", "event_timestamp": "2025-01-01T00:00:00Z",
            "record_id": 21,
        }

    def test_old_payload_and_duplicate_upload(self):
        first = self.client.post(self.url, [self.payload()], format="json")
        second = self.client.post(self.url, [self.payload()], format="json")
        self.assertEqual(first.status_code, 201)
        self.assertEqual(first.data["saved"], 1)
        self.assertEqual(second.data["duplicates"], 1)
        event = WindowsEvent.objects.get(agent=self.agent, record_id=21)
        self.assertEqual(event.event_type, "unclean_restart")
        self.assertIsNone(event.normalized_severity)

    def test_invalid_batch_is_rejected(self):
        response = self.client.post(self.url, [{"event_id": "bad"}], format="json")
        self.assertEqual(response.status_code, 400)

    @override_settings(WINDOWS_EVENT_RAW_XML_ENABLED=False)
    def test_raw_xml_disabled_by_default(self):
        payload = self.payload()
        payload["raw_event_xml"] = "<Event />"
        response = self.client.post(self.url, [payload], format="json")
        self.assertEqual(response.status_code, 201)
        self.assertIsNone(WindowsEvent.objects.get(agent=self.agent, record_id=21).raw_event_xml)

    @override_settings(WINDOWS_EVENT_RAW_XML_ENABLED=True)
    def test_sensitive_xml_is_omitted_without_rejecting_event(self):
        payload = self.payload()
        payload["raw_event_xml"] = '<Event><Data Name="AccessToken">secret</Data></Event>'
        response = self.client.post(self.url, [payload], format="json")
        self.assertEqual(response.status_code, 201)
        event = WindowsEvent.objects.get(agent=self.agent, record_id=21)
        self.assertIsNone(event.raw_event_xml)
        self.assertEqual(event.raw_xml_status, "omitted_sensitive")


class WindowsEventDashboardTests(TestCase):
    def setUp(self):
        from django.contrib.auth import get_user_model
        self.user = get_user_model().objects.create_user("staff", password="strong-test-password", is_staff=True)
        self.client.force_login(self.user)
        self.agent = Agent.objects.create(hostname="dashboard-pc", username="tester", os_version="Windows")
        self.event = WindowsEvent.objects.create(
            agent=self.agent, channel="System", provider="Unknown", event_id=909,
            event_timestamp=datetime(2025, 1, 1, tzinfo=dt_timezone.utc), record_id=4,
            normalized_severity=None, message="unique dashboard phrase",
        )

    def test_list_search_and_null_severity_bucket(self):
        response = self.client.get(reverse("windows-event-list"), {"q": "unique dashboard phrase"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "dashboard-pc")
        self.assertEqual(response.context["totals"]["critical"], 0)

    def test_detail_keeps_raw_xml_hidden_from_non_superuser(self):
        self.event.raw_event_xml = "<Event />"
        self.event.raw_xml_status = "stored"
        self.event.save(update_fields=["raw_event_xml", "raw_xml_status"])
        response = self.client.get(reverse("windows-event-detail", args=[self.event.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "<Event />")
