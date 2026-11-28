
from django.db import transaction
from django.shortcuts import get_object_or_404

from rest_framework.decorators import api_view
from rest_framework.response import Response
from rest_framework import status

from agents.models import Agent

from .serializers import (
    HardwareMetricSerializer,
    LogicalDriveMetricSerializer,
    DiskIOMetricSerializer,
    ProcessMetricSerializer,
)


@api_view(["POST"])
def submit_metrics(request, agent_id):
    agent = get_object_or_404(Agent, agent_id=agent_id)

    serializer = HardwareMetricSerializer(data=request.data)

    if serializer.is_valid():
        metric = serializer.save(agent=agent)

        return Response(
            {
                "message": "Hardware metrics saved successfully",
                "hostname": agent.hostname,
                "metric_id": metric.id,
            },
            status=status.HTTP_201_CREATED,
        )

    return Response(
        serializer.errors,
        status=status.HTTP_400_BAD_REQUEST,
    )


@api_view(["POST"])
def submit_drive_metrics(request, agent_id):
    agent = get_object_or_404(Agent, agent_id=agent_id)

    if not isinstance(request.data, list):
        return Response(
            {"error": "Expected a list of drive metrics"},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if len(request.data) > 32:
        return Response(
            {"error": "Maximum 32 logical drives allowed"},
            status=status.HTTP_400_BAD_REQUEST,
        )

    serializer = LogicalDriveMetricSerializer(
        data=request.data,
        many=True,
    )

    if serializer.is_valid():
        with transaction.atomic():
            records = [
                LogicalDriveMetricSerializer().create(
                    {**item, "agent": agent}
                )
                for item in serializer.validated_data
            ]

        return Response(
            {
                "message": "Drive metrics saved successfully",
                "hostname": agent.hostname,
                "records_saved": len(records),
            },
            status=status.HTTP_201_CREATED,
        )

    return Response(
        serializer.errors,
        status=status.HTTP_400_BAD_REQUEST,
    )


@api_view(["POST"])
def submit_disk_io_metrics(request, agent_id):
    agent = get_object_or_404(Agent, agent_id=agent_id)

    if not isinstance(request.data, list):
        return Response(
            {"error": "Expected a list of disk I/O metrics"},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if len(request.data) > 32:
        return Response(
            {"error": "Maximum 32 disk devices allowed"},
            status=status.HTTP_400_BAD_REQUEST,
        )

    serializer = DiskIOMetricSerializer(
        data=request.data,
        many=True,
    )

    if serializer.is_valid():
        with transaction.atomic():
            records = [
                DiskIOMetricSerializer().create(
                    {**item, "agent": agent}
                )
                for item in serializer.validated_data
            ]

        return Response(
            {
                "message": "Disk I/O metrics saved successfully",
                "hostname": agent.hostname,
                "records_saved": len(records),
            },
            status=status.HTTP_201_CREATED,
        )

    return Response(
        serializer.errors,
        status=status.HTTP_400_BAD_REQUEST,
    )


@api_view(["POST"])
def submit_process_metrics(request, agent_id):
    agent = get_object_or_404(Agent, agent_id=agent_id)

    if not isinstance(request.data, list):
        return Response(
            {"error": "Expected a list of process metrics"},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if len(request.data) > 20:
        return Response(
            {"error": "Maximum 20 processes allowed per submission"},
            status=status.HTTP_400_BAD_REQUEST,
        )

    serializer = ProcessMetricSerializer(
        data=request.data,
        many=True,
    )

    if serializer.is_valid():
        with transaction.atomic():
            records = [
                ProcessMetricSerializer().create(
                    {**item, "agent": agent}
                )
                for item in serializer.validated_data
            ]

        return Response(
            {
                "message": "Process metrics saved successfully",
                "hostname": agent.hostname,
                "records_saved": len(records),
            },
            status=status.HTTP_201_CREATED,
        )

    return Response(
        serializer.errors,
        status=status.HTTP_400_BAD_REQUEST,
    )
