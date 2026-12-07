"""Strict DRF Serializers validating API payloads before invoking the Domain Engine."""

from __future__ import annotations

from rest_framework import serializers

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


class CreateJunctionSerializer(serializers.Serializer):
    id = serializers.SlugField(max_length=64, required=False, allow_blank=True)
    name = serializers.CharField(max_length=120)
    description = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")
    controller_sim_mode = serializers.ChoiceField(
        choices=[m.value for m in ControllerSimMode],
        required=False,
        default=ControllerSimMode.AUTO_ACK.value,
    )
    yellow_seconds = serializers.FloatField(min_value=1.0, max_value=30.0, required=False, default=5.0)
    all_red_seconds = serializers.FloatField(min_value=1.0, max_value=30.0, required=False, default=2.0)
    min_green_seconds = serializers.FloatField(min_value=2.0, max_value=60.0, required=False, default=6.0)
    ack_timeout_seconds = serializers.FloatField(min_value=1.0, max_value=30.0, required=False, default=6.0)
    starvation_threshold_seconds = serializers.FloatField(
        min_value=5.0, max_value=300.0, required=False, default=30.0
    )


class TelemetryEventSerializer(serializers.Serializer):
    event_id = serializers.CharField(max_length=128)
    junction_id = serializers.SlugField(max_length=64, required=False, default="junction-a")
    direction = serializers.ChoiceField(choices=[d.value for d in Direction])
    event_type = serializers.ChoiceField(choices=[e.value for e in TelemetryEventType])
    vehicle_id = serializers.CharField(max_length=100)
    vehicle_type = serializers.ChoiceField(choices=[v.value for v in VehicleType])
    sequence_no = serializers.IntegerField(min_value=1)
    timestamp = serializers.DateTimeField()

    def validate_event_id(self, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise serializers.ValidationError("event_id must not be blank.")
        return cleaned

    def validate_vehicle_id(self, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise serializers.ValidationError("vehicle_id must not be blank.")
        return cleaned


class JunctionCommandSerializer(serializers.Serializer):
    command_type = serializers.ChoiceField(choices=[c.value for c in CommandType])
    direction = serializers.ChoiceField(
        choices=[d.value for d in Direction],
        required=False,
        allow_null=True,
    )
    axis = serializers.ChoiceField(
        choices=[a.value for a in Axis],
        required=False,
        allow_null=True,
    )
    duration_seconds = serializers.FloatField(
        min_value=5.0,
        max_value=180.0,
        required=False,
        allow_null=True,
    )
    sim_mode = serializers.ChoiceField(
        choices=[m.value for m in ControllerSimMode],
        required=False,
        allow_null=True,
    )
    operator_id = serializers.CharField(max_length=64, required=False, default="operator-console")
    reason = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")

    def validate(self, attrs: dict) -> dict:
        cmd = attrs["command_type"]
        if cmd == CommandType.MANUAL_GREEN_REQUEST.value:
            if not attrs.get("direction") and not attrs.get("axis"):
                raise serializers.ValidationError(
                    {"direction": "MANUAL_GREEN_REQUEST requires either 'direction' or 'axis'."}
                )
        if cmd == CommandType.SET_CONTROLLER_SIM_MODE.value and not attrs.get("sim_mode"):
            raise serializers.ValidationError(
                {"sim_mode": "SET_CONTROLLER_SIM_MODE requires 'sim_mode'."}
            )
        return attrs


class ControllerAckSerializer(serializers.Serializer):
    junction_id = serializers.SlugField(max_length=64, required=False, default="junction-a")
    ack_type = serializers.ChoiceField(
        choices=[a.value for a in ControllerAckType],
        required=False,
    )
    # Alias `status` accepted as well so callers sending `{"status": "ACK"}` or `{"ack_type": "ACK"}` both work!
    status = serializers.ChoiceField(
        choices=[a.value for a in ControllerAckType],
        required=False,
    )
    command_id = serializers.CharField(
        max_length=64,
        required=False,
        allow_blank=True,
        allow_null=True,
    )
    delay_seconds = serializers.FloatField(
        min_value=0.2,
        max_value=30.0,
        required=False,
        allow_null=True,
    )
    reported_signals = serializers.DictField(
        child=serializers.ChoiceField(choices=[c.value for c in SignalColor]),
        required=False,
        allow_null=True,
    )
    reason = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")

    def validate(self, attrs: dict) -> dict:
        resolved = attrs.get("ack_type") or attrs.get("status")
        if not resolved:
            raise serializers.ValidationError(
                {"ack_type": "Provide 'ack_type' (or 'status'): ACK, NACK, OFFLINE, DELAYED_ACK, or ONLINE."}
            )
        attrs["resolved_ack_type"] = resolved
        return attrs
