
from django.db import transaction
from django.utils import timezone

from rest_framework.decorators import api_view
from rest_framework.response import Response
from rest_framework import status

from agents.models import Agent
from agents.services import record_agent_heartbeat

from .serializers import NetworkMetricSerializer


@api_view(["POST"])
def submit_network_metrics(request, agent_id):
    try:
        agent = Agent.objects.get(agent_id=agent_id)

    except Agent.DoesNotExist:
        return Response(
            {"error": "Agent not found"},
            status=status.HTTP_404_NOT_FOUND
        )

    serializer = NetworkMetricSerializer(data=request.data)

    if not serializer.is_valid():
        return Response(
            serializer.errors,
            status=status.HTTP_400_BAD_REQUEST
        )

    try:
        with transaction.atomic():
            serializer.save(agent=agent)

            heartbeat_result = record_agent_heartbeat(
                agent.agent_id
            )

    except Agent.DoesNotExist:
        return Response(
            {"error": "Agent not found"},
            status=status.HTTP_404_NOT_FOUND
        )

    agent = heartbeat_result["agent"]
    current_time = heartbeat_result["last_seen"]

    return Response(
        {
            "message": "Network metrics and heartbeat received successfully",
            "hostname": agent.hostname,
            "status": agent.status,
            "last_seen": timezone.localtime(
                current_time
            ).isoformat(),
            "network_metrics_saved": True,
            "downtime_resolved": heartbeat_result[
                "downtime_resolved"
            ],
            "downtime_seconds": heartbeat_result[
                "downtime_seconds"
            ]
        },
        status=status.HTTP_201_CREATED
    )
