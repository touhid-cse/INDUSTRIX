
import time
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from agents.models import Agent
from agents.services import (
    HEARTBEAT_TIMEOUT_SECONDS,
    mark_agent_offline
)


class Command(BaseCommand):

    help = "Check agent heartbeat and update online/offline status"

    def add_arguments(self, parser):
        parser.add_argument(
            "--interval",
            type=int,
            default=5,
            help="Seconds between status checks"
        )

    def handle(self, *args, **options):
        interval = max(1, options["interval"])

        self.stdout.write(
            self.style.SUCCESS(
                "INDUSTRIX Status Checker Started"
            )
        )

        self.stdout.write(
            f"Heartbeat timeout: {HEARTBEAT_TIMEOUT_SECONDS} seconds"
        )

        self.stdout.write(
            f"Check interval: {interval} seconds"
        )

        try:
            while True:
                cutoff_time = (
                    timezone.now()
                    - timedelta(
                        seconds=HEARTBEAT_TIMEOUT_SECONDS
                    )
                )

                stale_agent_ids = list(
                    Agent.objects.filter(
                        status="online",
                        last_seen__lt=cutoff_time
                    ).values_list(
                        "agent_id",
                        flat=True
                    )
                )

                for agent_id in stale_agent_ids:
                    try:
                        marked_offline = mark_agent_offline(
                            agent_id,
                            cutoff_time
                        )

                        if marked_offline:
                            agent = Agent.objects.only(
                                "hostname"
                            ).get(agent_id=agent_id)

                            self.stdout.write(
                                self.style.WARNING(
                                    f"{agent.hostname} marked OFFLINE"
                                )
                            )

                    except Agent.DoesNotExist:
                        continue

                time.sleep(interval)

        except KeyboardInterrupt:
            self.stdout.write(
                self.style.SUCCESS(
                    "\nINDUSTRIX Status Checker Stopped."
                )
            )
