"""API routes supporting both trailing and non-trailing slashes seamlessly."""

from django.urls import re_path

from .views import (
    ControllerAckView,
    HealthCheckView,
    JunctionCommandView,
    JunctionDetailView,
    JunctionHistoryView,
    JunctionListCreateView,
    TelemetryIngestView,
    junction_sse_view,
)

urlpatterns = [
    re_path(r"^health/?$", HealthCheckView.as_view(), name="health-check"),
    re_path(r"^telemetry/events/?$", TelemetryIngestView.as_view(), name="telemetry-events"),
    re_path(r"^controller/ack/?$", ControllerAckView.as_view(), name="controller-ack"),
    re_path(r"^junctions/?$", JunctionListCreateView.as_view(), name="junction-list-create"),
    re_path(
        r"^junctions/(?P<junction_id>[-a-zA-Z0-9_]+)/?$",
        JunctionDetailView.as_view(),
        name="junction-detail",
    ),
    re_path(
        r"^junctions/(?P<junction_id>[-a-zA-Z0-9_]+)/commands/?$",
        JunctionCommandView.as_view(),
        name="junction-commands",
    ),
    re_path(
        r"^junctions/(?P<junction_id>[-a-zA-Z0-9_]+)/history/?$",
        JunctionHistoryView.as_view(),
        name="junction-history",
    ),
    re_path(
        r"^junctions/(?P<junction_id>[-a-zA-Z0-9_]+)/stream/?$",
        junction_sse_view,
        name="junction-stream",
    ),
]
