from django.urls import path
from . import views


urlpatterns = [
    path(
        "register/",
        views.register_agent,
        name="register-agent"
    ),

    path(
        "<uuid:agent_id>/heartbeat/",
        views.agent_heartbeat,
        name="agent-heartbeat"
    ),

    path(
        "<uuid:agent_id>/hardware/",
        views.submit_hardware_configuration,
        name="submit-hardware-configuration"
    ),

    path(
        "<uuid:agent_id>/hardware/history/",
        views.hardware_change_history,
        name="hardware-change-history"
    ),

    path(
        "<uuid:agent_id>/software/",
        views.submit_software_inventory,
        name="submit-software-inventory"
    ),
    path(
        "<uuid:agent_id>/software/history/",
        views.software_change_history,
        name="software-change-history"
    ),
]
