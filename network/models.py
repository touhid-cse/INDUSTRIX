from django.db import models
from agents.models import Agent


class NetworkMetric(models.Model):

    agent = models.ForeignKey(
        Agent,
        on_delete=models.CASCADE,
        related_name='network_metrics'
    )

    local_ip = models.GenericIPAddressField(
        null=True,
        blank=True
    )

    mac_address = models.CharField(
        max_length=50,
        blank=True
    )

    gateway = models.GenericIPAddressField(
        null=True,
        blank=True
    )

    server_latency = models.FloatField(
        null=True,
        blank=True
    )

    recorded_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.agent.hostname} - Network"
    