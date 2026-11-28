
from rest_framework import serializers
from .models import NetworkMetric


class NetworkMetricSerializer(serializers.ModelSerializer):

    class Meta:
        model = NetworkMetric

        fields = [
            "local_ip",
            "mac_address",
            "server_latency",
            "recorded_at"
        ]

        read_only_fields = ["recorded_at"]
