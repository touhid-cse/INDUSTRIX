
from django.urls import path
from . import views
from windows_events import views as windows_event_views


urlpatterns = [

    path(
        "windows-events/",
        windows_event_views.windows_event_list,
        name="windows-event-list",
    ),
    path(
        "windows-events/<int:event_id>/",
        windows_event_views.windows_event_detail,
        name="windows-event-detail",
    ),

    # Dashboard
    path("", views.dashboard_home, name="dashboard-home"),

    # Organization Management
    path(
        "organizations/create/",
        views.create_organization,
        name="create-organization"
    ),
    path(
        "organizations/<int:organization_id>/update/",
        views.update_organization,
        name="update-organization"
    ),
    path(
        "organizations/<int:organization_id>/settings/",
        views.organization_settings,
        name="organization-settings"
    ),
    path(
        "organizations/<int:organization_id>/delete/",
        views.delete_organization,
        name="delete-organization"
    ),

    # Domain Management
    path(
        "domains/create/",
        views.create_domain,
        name="create-domain"
    ),
    path(
        "domains/<int:domain_id>/update/",
        views.update_domain,
        name="update-domain"
    ),
    path(
        "domains/<int:domain_id>/settings/",
        views.domain_settings,
        name="domain-settings"
    ),
    path(
        "domains/<int:domain_id>/delete/",
        views.delete_domain,
        name="delete-domain"
    ),

    # Organizational Unit Management
    path(
        "ous/create/",
        views.create_ou,
        name="create-ou"
    ),
    path(
        "ous/<int:ou_id>/update/",
        views.update_ou,
        name="update-ou"
    ),
    path(
        "ous/<int:ou_id>/settings/",
        views.ou_settings,
        name="ou-settings"
    ),
    path(
        "ous/<int:ou_id>/delete/",
        views.delete_ou,
        name="delete-ou"
    ),

    # Agent Assignment
    path(
        "agent/<uuid:agent_id>/assign-ou/",
        views.assign_agent_to_ou,
        name="assign-agent-to-ou"
    ),
    path(
        "agent/<uuid:agent_id>/remove-ou/",
        views.remove_agent_from_ou,
        name="remove-agent-from-ou"
    ),
    path(
        "agents/bulk-action/",
        views.bulk_agent_action,
        name="bulk-agent-action"
    ),

    # Endpoint Details
    path(
        "endpoint/<uuid:agent_id>/",
        views.endpoint_details,
        name="endpoint_details"
    ),

    # Endpoint Live Data API
    path(
        "api/endpoint/<uuid:agent_id>/live/",
        views.endpoint_live_data,
        name="endpoint_live_data"
    ),
    path(
        "api/endpoints/live/",
        views.endpoints_live_data,
        name="endpoints_live_data",
    ),
]
