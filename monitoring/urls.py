
from django.urls import path
from . import views

urlpatterns = [
    path(
        "<uuid:agent_id>/metrics/",
        views.submit_metrics,
        name="submit-metrics",
    ),
    path(
        "<uuid:agent_id>/drives/",
        views.submit_drive_metrics,
        name="submit-drive-metrics",
    ),
    path(
        "<uuid:agent_id>/disk-io/",
        views.submit_disk_io_metrics,
        name="submit-disk-io-metrics",
    ),
    path(
        "<uuid:agent_id>/processes/",
        views.submit_process_metrics,
        name="submit-process-metrics",
    ),
]
