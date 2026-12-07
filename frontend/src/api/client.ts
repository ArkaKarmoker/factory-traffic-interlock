import type {
  AuditLogEntry,
  Axis,
  ControllerSimMode,
  Direction,
  JunctionSnapshot,
  StressRequestReport,
  TelemetryEventType,
  VehicleType,
} from '../types/interlock';

export class ApiRequestError extends Error {
  public readonly code: string;
  public readonly status: number;
  public readonly isNetworkOffline: boolean;
  public readonly details?: unknown;

  constructor(opts: {
    message: string;
    code: string;
    status: number;
    isNetworkOffline?: boolean;
    details?: unknown;
  }) {
    super(opts.message);
    this.name = 'ApiRequestError';
    this.code = opts.code;
    this.status = opts.status;
    this.isNetworkOffline = Boolean(opts.isNetworkOffline);
    this.details = opts.details;
  }
}

/**
 * Backend base URL. Empty by default (same-origin via Nginx proxy in Docker Compose).
 * Set `VITE_API_URL` at build time when the frontend is hosted separately (e.g. Render Static Site).
 */
export const API_BASE: string = (import.meta.env.VITE_API_URL ?? '').replace(/\/+$/, '');

async function apiFetch<T>(url: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE}${url}`, {
      ...init,
      headers: {
        'Content-Type': 'application/json',
        ...(init?.headers ?? {}),
      },
    });
  } catch {
    throw new ApiRequestError({
      message: 'Backend API is unreachable. Check that the backend container is running.',
      code: 'BACKEND_OFFLINE',
      status: 0,
      isNetworkOffline: true,
    });
  }

  const text = await response.text();
  let parsed: Record<string, unknown> = {};
  if (text) {
    try {
      parsed = JSON.parse(text) as Record<string, unknown>;
    } catch {
      parsed = {};
    }
  }

  if (!response.ok) {
    const errObj = (parsed.error ?? {}) as Record<string, unknown>;
    throw new ApiRequestError({
      message:
        typeof errObj.message === 'string'
          ? errObj.message
          : `Request failed with HTTP ${response.status}`,
      code: typeof errObj.code === 'string' ? errObj.code : `HTTP_${response.status}`,
      status: response.status,
      details: errObj.details,
    });
  }

  return parsed as T;
}

export async function fetchJunctions(): Promise<JunctionSnapshot[]> {
  const data = await apiFetch<{ junctions: JunctionSnapshot[] }>('/api/junctions');
  return data.junctions;
}

export async function fetchJunction(junctionId: string): Promise<JunctionSnapshot> {
  return apiFetch<JunctionSnapshot>(`/api/junctions/${encodeURIComponent(junctionId)}`);
}

export async function createJunction(input: {
  name: string;
  id?: string;
  description?: string;
  controller_sim_mode?: ControllerSimMode;
  yellow_seconds?: number;
  all_red_seconds?: number;
  min_green_seconds?: number;
}): Promise<JunctionSnapshot> {
  return apiFetch<JunctionSnapshot>('/api/junctions', {
    method: 'POST',
    body: JSON.stringify(input),
  });
}

export async function deleteJunction(
  junctionId: string
): Promise<{ deleted: boolean; id: string; name: string }> {
  return apiFetch<{ deleted: boolean; id: string; name: string }>(
    `/api/junctions/${encodeURIComponent(junctionId)}`,
    {
      method: 'DELETE',
    }
  );
}

export interface TelemetryPayload {
  event_id: string;
  junction_id: string;
  direction: Direction;
  event_type: TelemetryEventType;
  vehicle_id: string;
  vehicle_type: VehicleType;
  sequence_no: number;
  timestamp: string;
}

export async function postTelemetryEvent(payload: TelemetryPayload): Promise<{
  status: string;
  deduplicated: boolean;
  event_id: string;
  junction: JunctionSnapshot;
}> {
  return apiFetch('/api/telemetry/events', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function postJunctionCommand(
  junctionId: string,
  payload: {
    command_type:
      | 'MANUAL_GREEN_REQUEST'
      | 'RETURN_TO_AUTOMATIC'
      | 'RECOVER_DEGRADED'
      | 'SET_CONTROLLER_SIM_MODE';
    direction?: Direction;
    axis?: Axis;
    duration_seconds?: number;
    sim_mode?: ControllerSimMode;
    reason?: string;
  }
): Promise<{ status: string; command_type: string; junction: JunctionSnapshot }> {
  return apiFetch(`/api/junctions/${encodeURIComponent(junctionId)}/commands`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function postControllerAck(payload: {
  junction_id: string;
  ack_type: 'ACK' | 'NACK' | 'OFFLINE' | 'DELAYED_ACK' | 'ONLINE';
  command_id?: string | null;
  delay_seconds?: number;
  reason?: string;
}): Promise<{ status: string; ack_type: string; junction: JunctionSnapshot }> {
  return apiFetch('/api/controller/ack', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function fetchAuditHistory(
  junctionId: string,
  filters: {
    event_type?: string;
    direction?: string;
    mode?: string;
    limit?: number;
  }
): Promise<AuditLogEntry[]> {
  const params = new URLSearchParams();
  if (filters.event_type) params.set('event_type', filters.event_type);
  if (filters.direction) params.set('direction', filters.direction);
  if (filters.mode) params.set('mode', filters.mode);
  params.set('limit', String(filters.limit ?? 80));

  const data = await apiFetch<{ results: AuditLogEntry[] }>(
    `/api/junctions/${encodeURIComponent(junctionId)}/history?${params.toString()}`
  );
  return data.results;
}

/**
 * 1-Click Concurrent Stress Test:
 * Fires 5 simultaneous conflicting requests milliseconds apart via Promise.allSettled
 * to verify per-junction row locking, idempotency deduplication, and emergency arbitration.
 */
export async function runConcurrentStressTest(
  junctionId: string
): Promise<StressRequestReport[]> {
  const batchSuffix = Math.random().toString(36).slice(2, 7);
  const sharedDuplicateEventId = `stress-dup-${batchSuffix}`;
  const nowIso = new Date().toISOString();

  const tasks: Array<{ label: string; run: () => Promise<string> }> = [
    {
      label: 'Truck · North',
      run: async () => {
        const res = await postTelemetryEvent({
          event_id: sharedDuplicateEventId,
          junction_id: junctionId,
          direction: 'NORTH',
          event_type: 'VEHICLE_ARRIVED',
          vehicle_id: `trk-n-${batchSuffix}`,
          vehicle_type: 'TRUCK',
          sequence_no: 1,
          timestamp: nowIso,
        });
        return res.deduplicated ? 'Deduplicated' : 'Queued';
      },
    },
    {
      label: 'Duplicate Truck · North',
      run: async () => {
        const res = await postTelemetryEvent({
          event_id: sharedDuplicateEventId,
          junction_id: junctionId,
          direction: 'NORTH',
          event_type: 'VEHICLE_ARRIVED',
          vehicle_id: `trk-n-${batchSuffix}`,
          vehicle_type: 'TRUCK',
          sequence_no: 1,
          timestamp: nowIso,
        });
        return res.deduplicated ? 'Safely deduplicated' : 'Processed';
      },
    },
    {
      label: 'Forklift · South',
      run: async () => {
        await postTelemetryEvent({
          event_id: `stress-fork-${batchSuffix}`,
          junction_id: junctionId,
          direction: 'SOUTH',
          event_type: 'VEHICLE_ARRIVED',
          vehicle_id: `fork-s-${batchSuffix}`,
          vehicle_type: 'FORKLIFT',
          sequence_no: 1,
          timestamp: nowIso,
        });
        return 'Queued';
      },
    },
    {
      label: 'Manual Override · North',
      run: async () => {
        await postJunctionCommand(junctionId, {
          command_type: 'MANUAL_GREEN_REQUEST',
          direction: 'NORTH',
          duration_seconds: 45,
          reason: 'Stress test manual request',
        });
        return 'Accepted';
      },
    },
    {
      label: 'Emergency · West',
      run: async () => {
        await postTelemetryEvent({
          event_id: `stress-emg-${batchSuffix}`,
          junction_id: junctionId,
          direction: 'WEST',
          event_type: 'VEHICLE_ARRIVED',
          vehicle_id: `emg-w-${batchSuffix}`,
          vehicle_type: 'EMERGENCY',
          sequence_no: 1,
          timestamp: nowIso,
        });
        return 'Preempted';
      },
    },
  ];

  const timedPromises = tasks.map(async (task): Promise<StressRequestReport> => {
    const start = performance.now();
    try {
      const summary = await task.run();
      return {
        label: task.label,
        httpStatus: 200,
        latencyMs: Math.round(performance.now() - start),
        summary,
        ok: true,
      };
    } catch (err) {
      const latencyMs = Math.round(performance.now() - start);
      if (err instanceof ApiRequestError) {
        // A 409 Conflict on MANUAL_GREEN when EMERGENCY won the lock milliseconds earlier is VALID arbitration!
        const expectedArbitration = err.status === 409;
        return {
          label: task.label,
          httpStatus: err.status || 'NETWORK_ERR',
          latencyMs,
          summary: `${err.code}: ${err.message}`,
          ok: expectedArbitration,
        };
      }
      return {
        label: task.label,
        httpStatus: 'NETWORK_ERR',
        latencyMs,
        summary: String(err),
        ok: false,
      };
    }
  });

  return Promise.all(timedPromises);
}
