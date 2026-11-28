from uuid import uuid4

from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient

from agents.models import Agent


class AgentRegistrationTests(TestCase):
    def test_repeat_registration_refreshes_collected_endpoint_identity(self):
        hardware_uuid = uuid4()
        agent = Agent.objects.create(
            hardware_uuid=hardware_uuid,
            hostname="old-host",
            username="old-user",
            os_version="old Windows build",
            ip_address="192.0.2.10",
            mac_address="00:11:22:33:44:55",
        )

        response = APIClient().post(
            reverse("register-agent"),
            {
                "agent_id": str(agent.agent_id),
                "hardware_uuid": str(hardware_uuid),
                "hostname": "new-host",
                "username": "new-user",
                "os_version": "new Windows build",
                "ip_address": "192.0.2.25",
                "mac_address": "aa:bb:cc:dd:ee:ff",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200, response.data)
        agent.refresh_from_db()
        self.assertEqual(agent.hostname, "new-host")
        self.assertEqual(agent.username, "new-user")
        self.assertEqual(agent.os_version, "new Windows build")
        self.assertEqual(agent.ip_address, "192.0.2.25")
        self.assertEqual(agent.mac_address, "aa:bb:cc:dd:ee:ff")
