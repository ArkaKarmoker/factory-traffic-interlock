"""PostgreSQL persistence models for junctions, queues, idempotency keys, and immutable audit logs."""

from __future__ import annotations

from django.core.exceptions import PermissionDenied
from django.db import models


def default_all_red() -> dict[str, str]:
    return {"NORTH": "RED", "SOUTH": "RED", "EAST": "RED", "WEST": "RED"}


class Junction(models.Model):
    id = models.SlugField(primary_key=True, max_length=64)
    name = models.CharField(max_length=120, unique=True)
    description = models.CharField(max_length=255, blank=True, default="")

    mode = models.CharField(max_length=24, default="AUTOMATIC", db_index=True)
    phase_step = models.CharField(max_length=32, default="SAFE_ALL_RED")

    desired_signals = models.JSONField(default=default_all_red)
    actual_signals = models.JSONField(default=default_all_red)

    phase_started_at = models.DateTimeField(null=True, blank=True)
    phase_deadline_at = models.DateTimeField(null=True, blank=True, db_index=True)

    pending_command_id = models.CharField(max_length=64, null=True, blank=True)
    ack_deadline_at = models.DateTimeField(null=True, blank=True, db_index=True)
    scheduled_ack_at = models.DateTimeField(null=True, blank=True, db_index=True)
    scheduled_ack_command_id = models.CharField(max_length=64, null=True, blank=True)

    manual_target_axis = models.CharField(max_length=8, null=True, blank=True)
    manual_target_direction = models.CharField(max_length=12, null=True, blank=True)
    manual_override_expires_at = models.DateTimeField(null=True, blank=True, db_index=True)

    emergency_target_axis = models.CharField(max_length=8, null=True, blank=True)
    degraded_reason = models.TextField(null=True, blank=True)

    controller_status = models.CharField(max_length=24, default="ONLINE")
    controller_sim_mode = models.CharField(max_length=24, default="AUTO_ACK")
    last_served_axis = models.CharField(max_length=8, null=True, blank=True)

    # Configurable per-junction timing parameters (defaults match spec: 5s YELLOW, 2s ALL_RED)
    yellow_seconds = models.FloatField(default=5.0)
    all_red_seconds = models.FloatField(default=2.0)
    min_green_seconds = models.FloatField(default=6.0)
    ack_timeout_seconds = models.FloatField(default=6.0)
    starvation_threshold_seconds = models.FloatField(default=30.0)

    version = models.BigIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["id"]

    def __str__(self) -> str:
        return f"{self.name} ({self.id})"


class VehicleState(models.Model):
    """Per-vehicle monotonic sequence tracker ensuring out-of-order safety and queue >= 0."""

    junction = models.ForeignKey(
        Junction,
        on_delete=models.CASCADE,
        related_name="vehicle_states",
    )
    vehicle_id = models.CharField(max_length=100)
    vehicle_type = models.CharField(max_length=32)
    direction = models.CharField(max_length=12)
    last_sequence_no = models.BigIntegerField()
    status = models.CharField(max_length=16, db_index=True)  # WAITING | CLEARED
    arrived_at = models.DateTimeField()
    updated_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["junction", "vehicle_id"],
                name="uniq_junction_vehicle_state",
            )
        ]
        indexes = [
            models.Index(fields=["junction", "status", "direction"]),
        ]


class ProcessedTelemetryEvent(models.Model):
    """Idempotency ledger deduplicating sensor events by globally unique event_id."""

    event_id = models.CharField(max_length=128, unique=True, db_index=True)
    junction = models.ForeignKey(
        Junction,
        on_delete=models.CASCADE,
        related_name="telemetry_events",
    )
    vehicle_id = models.CharField(max_length=100)
    vehicle_type = models.CharField(max_length=32)
    direction = models.CharField(max_length=12)
    event_type = models.CharField(max_length=32)
    sequence_no = models.BigIntegerField()
    event_timestamp = models.DateTimeField()
    outcome = models.CharField(max_length=40)
    processed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-processed_at"]


class AuditLog(models.Model):
    """Immutable append-only audit trail for safety compliance and post-incident forensics."""

    junction = models.ForeignKey(
        Junction,
        on_delete=models.CASCADE,
        related_name="audit_logs",
    )
    event_type = models.CharField(max_length=64, db_index=True)
    direction = models.CharField(max_length=12, null=True, blank=True, db_index=True)
    mode = models.CharField(max_length=24, db_index=True)
    actor = models.CharField(max_length=64)
    message = models.TextField()
    before_state = models.JSONField(default=dict)
    after_state = models.JSONField(default=dict)
    metadata = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["junction", "-created_at"]),
            models.Index(fields=["junction", "event_type"]),
            models.Index(fields=["junction", "direction"]),
            models.Index(fields=["junction", "mode"]),
        ]

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise PermissionDenied("AuditLog records are immutable and cannot be updated.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionDenied("AuditLog records are immutable and cannot be deleted.")
