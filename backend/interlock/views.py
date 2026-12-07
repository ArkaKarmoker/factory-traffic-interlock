"""REST API Views and async Server-Sent Events (SSE) endpoint."""

from __future__ import annotations

from asgiref.sync import sync_to_async
from django.db import connection
from django.http import JsonResponse, StreamingHttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from domain.entities import (
    ControllerFeedbackInput,
    OperatorCommandInput,
    TelemetryInput,
)
from domain.enums import (
    Axis,
    CommandType,
    ControllerAckType,
    ControllerSimMode,
    Direction,
    SignalColor,
    TelemetryEventType,
    VehicleType,
)

from .exceptions import JunctionNotFoundError
from .pubsub import check_redis_health, sse_junction_stream
from .serializers import (
    ControllerAckSerializer,
    CreateJunctionSerializer,
    JunctionCommandSerializer,
    TelemetryEventSerializer,
)
from .services import InterlockApplicationService


class HealthCheckView(APIView):
    @extend_schema(
        operation_id="health_check",
        summary="System health check (PostgreSQL + Redis)",
        responses={200: OpenApiTypes.OBJECT},
    )
    def get(self, request: Request) -> Response:
        db_ok = True
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
                cursor.fetchone()
        except Exception:
            db_ok = False

        redis_ok = check_redis_health()
        overall = "healthy" if db_ok else "unhealthy"
        return Response(
            {
                "status": overall,
                "database": "connected" if db_ok else "disconnected",
                "redis_pubsub": "connected" if redis_ok else "degraded_fallback",
            },
            status=status.HTTP_200_OK if db_ok else status.HTTP_503_SERVICE_UNAVAILABLE,
        )


class JunctionListCreateView(APIView):
    @extend_schema(
        operation_id="junctions_list",
        summary="List all configured factory junctions and live telemetry",
        responses={200: OpenApiTypes.OBJECT},
    )
    def get(self, request: Request) -> Response:
        InterlockApplicationService.seed_default_junctions()
        junctions = InterlockApplicationService.list_junctions()
        return Response({"junctions": junctions, "count": len(junctions)})

    @extend_schema(
        operation_id="junctions_create",
        summary="Create and initialize a new factory junction dynamically (e.g., Junction B)",
        request=CreateJunctionSerializer,
        responses={201: OpenApiTypes.OBJECT},
    )
    def post(self, request: Request) -> Response:
        serializer = CreateJunctionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        v = serializer.validated_data
        created = InterlockApplicationService.create_junction(
            junction_id=v.get("id") or None,
            name=v["name"],
            description=v.get("description", ""),
            controller_sim_mode=v["controller_sim_mode"],
            yellow_seconds=v["yellow_seconds"],
            all_red_seconds=v["all_red_seconds"],
            min_green_seconds=v["min_green_seconds"],
            ack_timeout_seconds=v["ack_timeout_seconds"],
            starvation_threshold_seconds=v["starvation_threshold_seconds"],
        )
        return Response(created, status=status.HTTP_201_CREATED)


class JunctionDetailView(APIView):
    @extend_schema(
        operation_id="junctions_retrieve",
        summary="Retrieve live state, queues, timers, and phase scores for a junction",
        responses={200: OpenApiTypes.OBJECT},
    )
    def get(self, request: Request, junction_id: str) -> Response:
        snapshot = InterlockApplicationService.get_junction_snapshot(junction_id)
        return Response(snapshot)

    @extend_schema(
        operation_id="junctions_delete",
        summary="Delete a configured junction (blocked if it is the last junction or in EMERGENCY mode)",
        responses={200: OpenApiTypes.OBJECT},
    )
    def delete(self, request: Request, junction_id: str) -> Response:
        result = InterlockApplicationService.delete_junction(junction_id)
        return Response(result, status=status.HTTP_200_OK)


class TelemetryIngestView(APIView):
    @extend_schema(
        operation_id="telemetry_events_create",
        summary="Idempotent vehicle telemetry ingestion (VEHICLE_ARRIVED / VEHICLE_CLEARED)",
        request=TelemetryEventSerializer,
        responses={200: OpenApiTypes.OBJECT},
    )
    def post(self, request: Request) -> Response:
        serializer = TelemetryEventSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        v = serializer.validated_data

        telemetry = TelemetryInput(
            event_id=v["event_id"],
            junction_id=v["junction_id"],
            direction=Direction(v["direction"]),
            event_type=TelemetryEventType(v["event_type"]),
            vehicle_id=v["vehicle_id"],
            vehicle_type=VehicleType(v["vehicle_type"]),
            sequence_no=v["sequence_no"],
            timestamp=v["timestamp"],
        )
        result = InterlockApplicationService.ingest_telemetry(telemetry)
        return Response(result, status=status.HTTP_200_OK)


class JunctionCommandView(APIView):
    @extend_schema(
        operation_id="junctions_commands_create",
        summary="Submit operator intent command (MANUAL_GREEN_REQUEST, RETURN_TO_AUTOMATIC, RECOVER_DEGRADED)",
        request=JunctionCommandSerializer,
        responses={200: OpenApiTypes.OBJECT},
    )
    def post(self, request: Request, junction_id: str) -> Response:
        serializer = JunctionCommandSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        v = serializer.validated_data

        cmd_input = OperatorCommandInput(
            command_type=CommandType(v["command_type"]),
            direction=Direction(v["direction"]) if v.get("direction") else None,
            axis=Axis(v["axis"]) if v.get("axis") else None,
            duration_seconds=v.get("duration_seconds"),
            sim_mode=ControllerSimMode(v["sim_mode"]) if v.get("sim_mode") else None,
            operator_id=v.get("operator_id", "operator-console"),
            reason=v.get("reason", ""),
        )
        result = InterlockApplicationService.execute_operator_command(junction_id, cmd_input)
        return Response(result, status=status.HTTP_200_OK)


class ControllerAckView(APIView):
    @extend_schema(
        operation_id="controller_ack_create",
        summary="Simulate PLC controller response (ACK, NACK, OFFLINE, DELAYED_ACK, ONLINE)",
        request=ControllerAckSerializer,
        responses={200: OpenApiTypes.OBJECT, 202: OpenApiTypes.OBJECT},
    )
    def post(self, request: Request) -> Response:
        serializer = ControllerAckSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        v = serializer.validated_data

        reported_map = None
        if v.get("reported_signals"):
            reported_map = {
                Direction(d): SignalColor(c) for d, c in v["reported_signals"].items()
            }

        ack_enum = ControllerAckType(v["resolved_ack_type"])
        feedback = ControllerFeedbackInput(
            ack_type=ack_enum,
            command_id=v.get("command_id") or None,
            delay_seconds=v.get("delay_seconds"),
            reported_signals=reported_map,
            reason=v.get("reason", ""),
        )
        result = InterlockApplicationService.process_controller_feedback(
            v["junction_id"], feedback
        )
        http_code = (
            status.HTTP_202_ACCEPTED
            if ack_enum == ControllerAckType.DELAYED_ACK
            else status.HTTP_200_OK
        )
        return Response(result, status=http_code)


class JunctionHistoryView(APIView):
    @extend_schema(
        operation_id="junctions_history_list",
        summary="Query immutable audit log with server-side filtering",
        parameters=[
            OpenApiParameter(name="event_type", type=str, required=False),
            OpenApiParameter(name="direction", type=str, required=False),
            OpenApiParameter(name="mode", type=str, required=False),
            OpenApiParameter(name="limit", type=int, required=False),
        ],
        responses={200: OpenApiTypes.OBJECT},
    )
    def get(self, request: Request, junction_id: str) -> Response:
        event_type = request.query_params.get("event_type") or None
        direction = request.query_params.get("direction") or None
        mode = request.query_params.get("mode") or None
        try:
            limit = int(request.query_params.get("limit", "100"))
        except ValueError:
            limit = 100

        logs = InterlockApplicationService.get_audit_history(
            junction_id,
            event_type=event_type,
            direction=direction,
            mode=mode,
            limit=limit,
        )
        return Response(
            {
                "junction_id": junction_id,
                "count": len(logs),
                "filters": {
                    "event_type": event_type,
                    "direction": direction,
                    "mode": mode,
                },
                "results": logs,
            }
        )


async def junction_sse_view(request, junction_id: str):
    """Async Server-Sent Events (SSE) endpoint streaming real-time junction state changes."""
    try:
        initial = await sync_to_async(
            InterlockApplicationService.get_junction_snapshot,
            thread_sensitive=True,
        )(junction_id)
    except JunctionNotFoundError as exc:
        return JsonResponse(
            {"error": {"code": "JUNCTION_NOT_FOUND", "message": str(exc)}},
            status=404,
        )

    response = StreamingHttpResponse(
        sse_junction_stream(junction_id, initial),
        content_type="text/event-stream",
    )
    response["Cache-Control"] = "no-cache"
    response["X-Accel-Buffering"] = "no"
    return response
