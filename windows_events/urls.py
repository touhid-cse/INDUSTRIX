
from django.urls import path
from . import views


urlpatterns = [
    path(
        "<uuid:agent_id>/windows-events/",
        views.submit_windows_events,
        name="submit-windows-events",
    ),
]
