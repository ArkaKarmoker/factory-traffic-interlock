export type Direction = 'NORTH' | 'SOUTH' | 'EAST' | 'WEST';
export type Axis = 'NS' | 'EW';
export type SignalColor = 'RED' | 'YELLOW' | 'GREEN';
export type OperatingMode = 'AUTOMATIC' | 'MANUAL' | 'EMERGENCY' | 'DEGRADED';
export type ControllerStatus = 'ONLINE' | 'OFFLINE' | 'NACKED' | 'TIMEOUT';
export type ControllerSimMode = 'AUTO_ACK' | 'MANUAL_ACK' | 'OFFLINE';
export type VehicleType = 'EMERGENCY' | 'TRUCK' | 'FORKLIFT' | 'EMPLOYEE_VEHICLE';
export type TelemetryEventType = 'VEHICLE_ARRIVED' | 'VEHICLE_CLEARED';

export interface WaitingVehicleItem {
  vehicle_id: string;
  vehicle_type: VehicleType;
  sequence_no: number;
  wait_seconds: number;
  arrived_at: string;
}

export interface ApproachDetail {
  total: number;
  by_type: Record<VehicleType, number>;
  vehicles: WaitingVehicleItem[];
}

export interface DirectionScoreInfo {
  direction: Direction;
  queue_size: number;
  priority_sum: number;
  oldest_wait_seconds: number;
  starvation_bonus: number;
  emergency_count: number;
  total_score: number;
}

export interface ScoreBreakdown {
  directions: Record<Direction, DirectionScoreInfo>;
  ns_score: number;
  ew_score: number;
  ns_emergency_count: number;
  ew_emergency_count: number;
  recommended_axis: Axis | null;
  emergency_axis: Axis | null;
}

export interface JunctionTimers {
  phase_remaining_seconds: number | null;
  ack_remaining_seconds: number | null;
  scheduled_ack_remaining_seconds: number | null;
  manual_remaining_seconds: number | null;
  phase_deadline_at: string | null;
  ack_deadline_at: string | null;
  manual_override_expires_at: string | null;
}

export interface JunctionSnapshot {
  id: string;
  name: string;
  description: string;
  version: number;
  mode: OperatingMode;
  phase_step: string;
  desired_signals: Record<Direction, SignalColor>;
  actual_signals: Record<Direction, SignalColor>;
  is_state_diverged: boolean;
  controller_status: ControllerStatus;
  controller_sim_mode: ControllerSimMode;
  pending_command_id: string | null;
  degraded_reason: string | null;
  manual_target_axis: Axis | null;
  manual_target_direction: Direction | null;
  emergency_target_axis: Axis | null;
  timers: JunctionTimers;
  config: {
    yellow_seconds: number;
    all_red_seconds: number;
    min_green_seconds: number;
    ack_timeout_seconds: number;
    starvation_threshold_seconds: number;
  };
  queues: Record<Direction, number>;
  approach_details: Record<Direction, ApproachDetail>;
  scores: ScoreBreakdown;
  server_timestamp: string;
  updated_at: string;
}

export interface AuditLogEntry {
  id: number;
  junction_id: string;
  event_type: string;
  direction: Direction | null;
  mode: OperatingMode;
  actor: string;
  message: string;
  before_state: Record<string, unknown>;
  after_state: Record<string, unknown>;
  metadata: Record<string, unknown>;
  created_at: string;
}

export interface StressRequestReport {
  label: string;
  httpStatus: number | 'NETWORK_ERR';
  latencyMs: number;
  summary: string;
  ok: boolean;
}
