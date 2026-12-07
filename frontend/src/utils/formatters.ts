import type {
  ControllerSimMode,
  ControllerStatus,
  Direction,
  OperatingMode,
  VehicleType,
} from '../types/interlock';

export function formatPhaseStep(step: string): string {
  const map: Record<string, string> = {
    NS_GREEN: 'North–South Green',
    NS_YELLOW: 'North–South Yellow',
    ALL_RED_TO_EW: 'All-Red Clearance',
    EW_GREEN: 'East–West Green',
    EW_YELLOW: 'East–West Yellow',
    ALL_RED_TO_NS: 'All-Red Clearance',
    SAFE_ALL_RED: 'All-Red Hold',
  };
  return map[step] ?? step.replaceAll('_', ' ');
}

export function formatMode(mode: OperatingMode): string {
  const map: Record<OperatingMode, string> = {
    AUTOMATIC: 'Automatic',
    MANUAL: 'Manual',
    EMERGENCY: 'Emergency',
    DEGRADED: 'Fail-Safe',
  };
  return map[mode];
}

export function formatDirection(dir: Direction | null): string {
  if (!dir) return '—';
  const map: Record<Direction, string> = {
    NORTH: 'North',
    SOUTH: 'South',
    EAST: 'East',
    WEST: 'West',
  };
  return map[dir];
}

export function formatVehicleType(vt: VehicleType): string {
  const map: Record<VehicleType, string> = {
    EMERGENCY: 'Emergency',
    TRUCK: 'Truck',
    FORKLIFT: 'Forklift',
    EMPLOYEE_VEHICLE: 'Employee',
  };
  return map[vt];
}

export function formatSimMode(mode: ControllerSimMode): string {
  const map: Record<ControllerSimMode, string> = {
    AUTO_ACK: 'Auto ACK',
    MANUAL_ACK: 'Manual ACK',
    OFFLINE: 'Offline',
  };
  return map[mode];
}

export function formatControllerStatus(status: ControllerStatus): string {
  const map: Record<ControllerStatus, string> = {
    ONLINE: 'Online',
    OFFLINE: 'Offline',
    NACKED: 'Rejected (NACK)',
    TIMEOUT: 'ACK Timeout',
  };
  return map[status];
}

export function formatEventType(eventType: string): string {
  const map: Record<string, string> = {
    JUNCTION_CREATED: 'Junction Created',
    VEHICLE_ARRIVED: 'Vehicle Arrived',
    VEHICLE_CLEARED: 'Vehicle Cleared',
    SIGNAL_COMMAND_ISSUED: 'Signal Command',
    CONTROLLER_ACKED: 'PLC Confirmed',
    CONTROLLER_DELAYED_ACK_SCHEDULED: 'Delayed ACK Queued',
    CONTROLLER_ONLINE: 'PLC Online',
    CONTROLLER_SIM_MODE_CHANGED: 'PLC Mode Changed',
    EMERGENCY_PREEMPTION_ACTIVATED: 'Emergency Preempt',
    EMERGENCY_PREEMPTED_MANUAL: 'Emergency Overrode Manual',
    EMERGENCY_CLEARED_RETURN_AUTO: 'Emergency Cleared',
    MANUAL_GREEN_REQUESTED: 'Manual Override',
    MANUAL_OVERRIDE_SUPERSEDED: 'Manual Updated',
    MANUAL_OVERRIDE_EXPIRED: 'Manual Expired',
    RETURNED_TO_AUTOMATIC: 'Auto Resumed',
    ENTERED_DEGRADED_FAIL_SAFE: 'Fail-Safe Engaged',
    DEGRADED_RECOVERED: 'Fail-Safe Cleared',
    STALE_SEQUENCE_IGNORED: 'Out-of-Order Ignored',
    UNMATCHED_CLEAR_CLAMPED: 'Empty Clear Clamped',
    CRASH_RECOVERY_INSPECTED: 'Crash Recovery',
  };
  return map[eventType] ?? eventType.replaceAll('_', ' ');
}

export function formatActor(actor: string): string {
  const map: Record<string, string> = {
    SENSOR: 'Sensor',
    SYSTEM: 'System',
    CONTROLLER: 'PLC',
    OPERATOR: 'Operator',
    'operator-console': 'Operator',
  };
  return map[actor] ?? actor;
}
