
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.contrib.auth.decorators import login_required, user_passes_test
from django.core.paginator import Paginator
from django.db.models import Q, Count
from django.shortcuts import render
from django.utils.dateparse import parse_date
from agents.models import Organization, Domain, OrganizationalUnit

from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.response import Response

from agents.models import Agent
from .models import WindowsEvent
from .serializers import (
    WindowsEventSerializer,
    redact_sensitive_event_text,
    sanitize_event_data,
)
from .classification import classify_event


@api_view(["POST"])
def submit_windows_events(request, agent_id):
    agent = get_object_or_404(Agent, agent_id=agent_id)

    if not isinstance(request.data, list):
        return Response(
            {"error": "Request body must be a list of Windows events."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if len(request.data) > 500:
        return Response(
            {"error": "Maximum 500 events are allowed per request."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    serializer = WindowsEventSerializer(
        data=request.data,
        many=True,
    )

    if not serializer.is_valid():
        return Response(
            serializer.errors,
            status=status.HTTP_400_BAD_REQUEST,
        )

    saved_count = 0
    duplicate_count = 0

    with transaction.atomic():
        for item in serializer.validated_data:
            event, created = WindowsEvent.objects.get_or_create(
                agent=agent,
                channel=item["channel"],
                record_id=item["record_id"],
                event_timestamp=item["event_timestamp"],
                defaults={
                    "provider": item.get("provider", ""),
                    "provider_guid": item.get("provider_guid"),
                    "event_id": item["event_id"],
                    "level": item.get("level", "unknown"),
                    "source_level": item.get("source_level"),
                    "message": item.get("message", ""),
                    "username": item.get("username", ""),
                    "computer_name": item.get("computer_name", ""),
                    "event_data": item.get("event_data", {}),
                    "source_metadata": item.get("source_metadata", {}),
                    "raw_event_xml": item.get("raw_event_xml"),
                    "raw_xml_status": item.get("raw_xml_status", "unavailable"),
                    **classify_event(item),
                },
            )

            if created:
                saved_count += 1
            else:
                duplicate_count += 1

    return Response(
        {
            "status": "success",
            "agent_id": str(agent.agent_id),
            "received": len(request.data),
            "saved": saved_count,
            "duplicates": duplicate_count,
        },
        status=status.HTTP_201_CREATED,
    )


@login_required
@user_passes_test(lambda user: user.is_staff)
def windows_event_list(request):
    events = WindowsEvent.objects.select_related(
        "agent", "agent__organizational_unit__domain__organization"
    )
    params = request.GET
    if params.get("agent_id"):
        events = events.filter(agent__agent_id=params["agent_id"])
    if params.get("agent"):
        events = events.filter(agent__hostname__icontains=params["agent"])
    for key, lookup in (
        ("organization", "agent__organizational_unit__domain__organization_id"),
        ("domain", "agent__organizational_unit__domain_id"),
        ("ou", "agent__organizational_unit_id"),
    ):
        value = params.get(key)
        if value and value.isdigit():
            events = events.filter(**{lookup: int(value)})
    for key, lookup in (("category", "category__iexact"),
                        ("subcategory", "subcategory__iexact"),
                        ("provider", "provider__icontains"),
                        ("event_id", "event_id"),
                        ("source_level", "source_level"),
                        ("severity", "normalized_severity"),
                        ("status", "classification_status")):
        value = params.get(key)
        if value:
            events = events.filter(**{lookup: value})
    for key, lookup in (("from", "event_timestamp__date__gte"),
                        ("to", "event_timestamp__date__lte")):
        value = parse_date(params.get(key, ""))
        if value:
            events = events.filter(**{lookup: value})
    query = params.get("q", "").strip()
    if query:
        events = events.filter(Q(message__icontains=query) | Q(summary__icontains=query))

    totals = events.aggregate(
        total=Count("id"),
        critical=Count("id", filter=Q(normalized_severity="critical")),
        errors=Count("id", filter=Q(normalized_severity="error")),
        warnings=Count("id", filter=Q(normalized_severity="warning")),
        informational=Count("id", filter=Q(normalized_severity="informational")),
        unclassified=Count("id", filter=Q(classification_status="unclassified")),
    )
    page = Paginator(events.order_by("-event_timestamp", "-id"), 50).get_page(
        params.get("page")
    )
    previous_query = params.copy()
    next_query = params.copy()
    if page.has_previous():
        previous_query["page"] = page.previous_page_number()
    if page.has_next():
        next_query["page"] = page.next_page_number()
    return render(request, "windows_events/event_list.html", {
        "page_obj": page, "totals": totals, "filters": params,
        "categories": WindowsEvent.objects.order_by().values_list(
            "category", flat=True
        ).distinct(),
        "organizations": Organization.objects.order_by("name"),
        "domains": Domain.objects.select_related("organization").order_by("name"),
        "ous": OrganizationalUnit.objects.select_related("domain").order_by("name"),
        "previous_url": "?" + previous_query.urlencode(),
        "next_url": "?" + next_query.urlencode(),
    })


@login_required
@user_passes_test(lambda user: user.is_staff)
def windows_event_detail(request, event_id):
    event = get_object_or_404(
        WindowsEvent.objects.select_related(
            "agent", "agent__organizational_unit__domain__organization"
        ), pk=event_id
    )
    return render(request, "windows_events/event_detail.html", {
        "event": event,
        "safe_message": redact_sensitive_event_text(event.message, event.event_data),
        "safe_event_data": sanitize_event_data(event.event_data),
        "safe_parsed_data": sanitize_event_data(event.parsed_data),
        "show_raw_xml": request.user.is_superuser,
    })
