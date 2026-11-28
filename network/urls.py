
from django.urls import path
from . import views

urlpatterns = [
    path(
        "<uuid:agent_id>/metrics/",
        views.submit_network_metrics,
        name="submit-network-metrics"
    ),
]
