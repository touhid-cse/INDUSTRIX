
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from .models import Agent, AgentDowntime


HEARTBEAT_TIMEOUT_SECONDS = 15


@transaction.atomic
def record_agent_heartbeat(agent_id):
    """
    Update Agent heartbeat and resolve any open downtime records.

    The Agent row is locked so heartbeat and offline detection
    cannot update the same Agent concurrently.
    """

    agent = Agent.objects.select_for_update().get(
        agent_id=agent_id
    )

    current_time = timezone.now()

    unresolved_records = list(
        AgentDowntime.objects.select_for_update().filter(
            agent=agent,
            is_resolved=False
        ).order_by("-offline_since")
    )

    resolved_downtime_seconds = None

    for downtime in unresolved_records:
        duration = current_time - downtime.offline_since

        downtime.online_again_at = current_time
        downtime.duration_seconds = max(
            0,
            int(duration.total_seconds())
        )
        downtime.is_resolved = True

        downtime.save(
            update_fields=[
                "online_again_at",
                "duration_seconds",
                "is_resolved"
            ]
        )

        if resolved_downtime_seconds is None:
            resolved_downtime_seconds = downtime.duration_seconds

    agent.status = "online"
    agent.last_seen = current_time

    agent.save(
        update_fields=[
            "status",
            "last_seen"
        ]
    )

    return {
        "agent": agent,
        "last_seen": current_time,
        "downtime_resolved": bool(unresolved_records),
        "downtime_seconds": resolved_downtime_seconds
    }


@transaction.atomic
def mark_agent_offline(agent_id, cutoff_time=None):
    """
    Mark a stale Agent offline and create one open downtime record.

    Returns True if the Agent was newly marked offline.
    """

    agent = Agent.objects.select_for_update().get(
        agent_id=agent_id
    )

    if agent.status != "online":
        return False

    if not agent.last_seen:
        return False

    if cutoff_time is None:
        cutoff_time = (
            timezone.now()
            - timedelta(seconds=HEARTBEAT_TIMEOUT_SECONDS)
        )

    if agent.last_seen >= cutoff_time:
        return False

    downtime_exists = AgentDowntime.objects.filter(
        agent=agent,
        is_resolved=False
    ).exists()

    agent.status = "offline"
    agent.save(update_fields=["status"])

    if not downtime_exists:
        offline_since = (
            agent.last_seen
            + timedelta(seconds=HEARTBEAT_TIMEOUT_SECONDS)
        )

        AgentDowntime.objects.create(
            agent=agent,
            offline_since=offline_since
        )

    return True
