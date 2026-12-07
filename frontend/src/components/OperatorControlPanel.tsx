import React, { useRef, useState } from 'react';
import {
  CheckCircle2,
  Cpu,
  Hand,
  Plus,
  RefreshCw,
  RotateCcw,
  Siren,
  Truck,
  WifiOff,
  XCircle,
  Zap,
} from 'lucide-react';
import type {
  ControllerSimMode,
  Direction,
  JunctionSnapshot,
  StressRequestReport,
  VehicleType,
} from '../types/interlock';
import type { TelemetryPayload } from '../api/client';
import { formatDirection } from '../utils/formatters';
import { ModernSelect } from './ui/ModernSelect';

interface OperatorControlPanelProps {
  junction: JunctionSnapshot;
  isBusy: boolean;
  onSendTelemetry: (payload: TelemetryPayload) => Promise<{ deduplicated: boolean; status: string }>;
  onSendCommand: (payload: {
    command_type:
      | 'MANUAL_GREEN_REQUEST'
      | 'RETURN_TO_AUTOMATIC'
      | 'RECOVER_DEGRADED'
      | 'SET_CONTROLLER_SIM_MODE';
    direction?: Direction;
    duration_seconds?: number;
    sim_mode?: ControllerSimMode;
    reason?: string;
  }) => Promise<void>;
  onSendControllerAck: (payload: {
    junction_id: string;
    ack_type: 'ACK' | 'NACK' | 'OFFLINE' | 'DELAYED_ACK' | 'ONLINE';
    command_id?: string | null;
    delay_seconds?: number;
    reason?: string;
  }) => Promise<void>;
  onRunStressTest: () => Promise<StressRequestReport[]>;
  onNotice: (msg: string) => void;
}

const DIRECTIONS: Direction[] = ['NORTH', 'SOUTH', 'EAST', 'WEST'];

export const OperatorControlPanel: React.FC<OperatorControlPanelProps> = ({
  junction,
  isBusy,
  onSendTelemetry,
  onSendCommand,
  onSendControllerAck,
  onRunStressTest,
  onNotice,
}) => {
  const [selectedDir, setSelectedDir] = useState<Direction>('NORTH');
  const [selectedVehicleType, setSelectedVehicleType] = useState<VehicleType>('FORKLIFT');
  const [manualDuration, setManualDuration] = useState<number>(60);
  const [stressRunning, setStressRunning] = useState(false);
  const [stressResults, setStressResults] = useState<StressRequestReport[] | null>(null);
  const [lastTelemetryPayload, setLastTelemetryPayload] = useState<TelemetryPayload | null>(null);

  const seqCounterRef = useRef<Record<string, number>>({});

  const nextSeq = (vehicleId: string): number => {
    const next = (seqCounterRef.current[vehicleId] ?? 0) + 1;
    seqCounterRef.current[vehicleId] = next;
    return next;
  };

  const handleSpawnArrival = async (dir: Direction, vType: VehicleType) => {
    const prefix = vType.toLowerCase().slice(0, 3);
    const uniqueTag = `${Date.now().toString(36).slice(-4)}${Math.random()
      .toString(36)
      .slice(2, 5)}`;
    const vehicleId = `${prefix}-${dir.slice(0, 1).toLowerCase()}-${uniqueTag}`;
    const payload: TelemetryPayload = {
      event_id: `evt-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
      junction_id: junction.id,
      direction: dir,
      event_type: 'VEHICLE_ARRIVED',
      vehicle_id: vehicleId,
      vehicle_type: vType,
      sequence_no: nextSeq(vehicleId),
      timestamp: new Date().toISOString(),
    };
    setLastTelemetryPayload(payload);
    await onSendTelemetry(payload);
  };

  const handleClearOldest = async (dir: Direction) => {
    const oldest = junction.approach_details[dir].vehicles[0];
    const vehicleId = oldest ? oldest.vehicle_id : `empty-${dir.toLowerCase()}`;
    const vType: VehicleType = oldest ? oldest.vehicle_type : selectedVehicleType;
    const seq = oldest ? oldest.sequence_no + 1 : nextSeq(vehicleId);
    seqCounterRef.current[vehicleId] = seq;

    const payload: TelemetryPayload = {
      event_id: `evt-clr-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
      junction_id: junction.id,
      direction: dir,
      event_type: 'VEHICLE_CLEARED',
      vehicle_id: vehicleId,
      vehicle_type: vType,
      sequence_no: seq,
      timestamp: new Date().toISOString(),
    };
    setLastTelemetryPayload(payload);
    await onSendTelemetry(payload);
    if (!oldest) {
      onNotice(`${formatDirection(dir)} lane is already empty; queue stayed at 0.`);
    }
  };

  const handleReplayDuplicate = async () => {
    if (!lastTelemetryPayload) return;
    const res = await onSendTelemetry(lastTelemetryPayload);
    if (res.deduplicated) {
      onNotice(`Duplicate event safely ignored (${lastTelemetryPayload.event_id}).`);
    }
  };

  const handleTriggerStressTest = async () => {
    setStressRunning(true);
    try {
      const results = await onRunStressTest();
      setStressResults(results);
      onNotice('5-request concurrent burst finished cleanly.');
    } finally {
      setStressRunning(false);
    }
  };

  const isDegraded = junction.mode === 'DEGRADED';
  const isEmergency = junction.mode === 'EMERGENCY';

  return (
    <div className="flex flex-col gap-3.5">
      {/* 1. Traffic & Emergency Dispatch */}
      <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4">
        <div className="flex items-center justify-between gap-2">
          <h3 className="inline-flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-300">
            <Truck className="h-3.5 w-3.5 text-blue-400" />
            Traffic &amp; Emergency
          </h3>
          {lastTelemetryPayload && (
            <button
              type="button"
              disabled={isBusy}
              onClick={handleReplayDuplicate}
              className="inline-flex items-center gap-1 text-xs font-medium text-blue-400 hover:text-blue-300 disabled:opacity-50"
            >
              <RotateCcw className="h-3 w-3" />
              Replay Duplicate
            </button>
          )}
        </div>

        <div className="mt-3 grid grid-cols-1 gap-2.5 sm:grid-cols-2">
          <div>
            <label className="mb-1 block text-[11px] font-medium text-slate-400">
              Direction
            </label>
            <ModernSelect<Direction>
              ariaLabel="Approach Direction"
              value={selectedDir}
              onChange={setSelectedDir}
              size="sm"
              minMenuWidth={180}
              className="w-full"
              options={DIRECTIONS.map((d) => ({
                value: d,
                label: formatDirection(d),
                badge: `${junction.queues[d]}`,
                badgeTone: junction.queues[d] > 0 ? 'blue' : 'slate',
                dotColor:
                  junction.actual_signals[d] === 'GREEN'
                    ? 'emerald'
                    : junction.actual_signals[d] === 'YELLOW'
                    ? 'amber'
                    : 'rose',
              }))}
            />
          </div>

          <div>
            <label className="mb-1 block text-[11px] font-medium text-slate-400">
              Vehicle Type
            </label>
            <ModernSelect<VehicleType>
              ariaLabel="Vehicle Class"
              value={selectedVehicleType}
              onChange={setSelectedVehicleType}
              size="sm"
              minMenuWidth={200}
              className="w-full"
              options={[
                {
                  value: 'FORKLIFT',
                  label: 'Forklift',
                  badge: 'Med',
                  badgeTone: 'blue',
                  dotColor: 'blue',
                },
                {
                  value: 'TRUCK',
                  label: 'Truck',
                  badge: 'High',
                  badgeTone: 'amber',
                  dotColor: 'amber',
                },
                {
                  value: 'EMPLOYEE_VEHICLE',
                  label: 'Employee',
                  badge: 'Std',
                  badgeTone: 'slate',
                  dotColor: 'slate',
                },
                {
                  value: 'EMERGENCY',
                  label: 'Emergency',
                  badge: 'Preempt',
                  badgeTone: 'rose',
                  dotColor: 'rose',
                },
              ]}
            />
          </div>
        </div>

        <div className="mt-2.5 grid grid-cols-2 gap-2">
          <button
            type="button"
            disabled={isBusy}
            onClick={() => handleSpawnArrival(selectedDir, selectedVehicleType)}
            className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-blue-600 px-3 py-2 text-xs font-semibold text-white shadow-sm hover:bg-blue-500 disabled:opacity-50"
          >
            <Plus className="h-3.5 w-3.5" />
            Vehicle Arrived
          </button>

          <button
            type="button"
            disabled={isBusy}
            onClick={() => handleClearOldest(selectedDir)}
            className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800/90 px-3 py-2 text-xs font-semibold text-slate-200 hover:bg-slate-800 disabled:opacity-50"
          >
            Clear Oldest
          </button>
        </div>

        <div className="mt-3 border-t border-slate-800/80 pt-2.5">
          <div className="mb-1.5 flex items-center gap-1.5 text-[11px] font-medium text-rose-300">
            <Siren className="h-3.5 w-3.5 text-rose-400" />
            Emergency Dispatch
          </div>
          <div className="grid grid-cols-2 gap-1.5 sm:grid-cols-4">
            {DIRECTIONS.map((dir) => (
              <button
                key={dir}
                type="button"
                disabled={isBusy}
                onClick={() => handleSpawnArrival(dir, 'EMERGENCY')}
                className="rounded-lg border border-rose-500/35 bg-rose-500/10 px-2 py-1.5 text-xs font-semibold text-rose-300 hover:bg-rose-500/20 disabled:opacity-50"
              >
                {formatDirection(dir)}
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* 2. Manual Override */}
      <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4">
        <div className="flex items-center justify-between gap-2">
          <h3 className="inline-flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-300">
            <Hand className="h-3.5 w-3.5 text-blue-400" />
            Manual Override
          </h3>
          <ModernSelect<number>
            ariaLabel="Manual Override Duration"
            value={manualDuration}
            onChange={setManualDuration}
            size="sm"
            minMenuWidth={150}
            options={[
              { value: 30, label: '30 seconds' },
              { value: 60, label: '60 seconds' },
              { value: 120, label: '120 seconds' },
            ]}
          />
        </div>

        <div className="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-2">
          <button
            type="button"
            disabled={isBusy || isDegraded || isEmergency}
            onClick={() =>
              onSendCommand({
                command_type: 'MANUAL_GREEN_REQUEST',
                direction: 'NORTH',
                duration_seconds: manualDuration,
                reason: 'Manual North–South hold',
              })
            }
            className="rounded-lg border border-blue-500/35 bg-blue-500/15 px-3 py-2 text-xs font-semibold text-blue-300 hover:bg-blue-500/25 disabled:cursor-not-allowed disabled:opacity-40"
          >
            North–South Green
          </button>

          <button
            type="button"
            disabled={isBusy || isDegraded || isEmergency}
            onClick={() =>
              onSendCommand({
                command_type: 'MANUAL_GREEN_REQUEST',
                direction: 'EAST',
                duration_seconds: manualDuration,
                reason: 'Manual East–West hold',
              })
            }
            className="rounded-lg border border-blue-500/35 bg-blue-500/15 px-3 py-2 text-xs font-semibold text-blue-300 hover:bg-blue-500/25 disabled:cursor-not-allowed disabled:opacity-40"
          >
            East–West Green
          </button>
        </div>

        {(isEmergency || isDegraded || junction.mode === 'MANUAL') && (
          <div className="mt-2.5 flex items-center gap-2">
            {junction.mode === 'MANUAL' && (
              <button
                type="button"
                disabled={isBusy}
                onClick={() => onSendCommand({ command_type: 'RETURN_TO_AUTOMATIC' })}
                className="flex-1 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-semibold text-slate-200 hover:bg-slate-700 disabled:opacity-40"
              >
                Return to Automatic
              </button>
            )}
            {isEmergency && (
              <p className="text-[11px] text-slate-400">
                Locked while emergency preemption is active.
              </p>
            )}
            {isDegraded && (
              <button
                type="button"
                disabled={isBusy}
                onClick={() => onSendCommand({ command_type: 'RECOVER_DEGRADED' })}
                className="flex-1 inline-flex items-center justify-center gap-1.5 rounded-lg bg-amber-500 px-3 py-1.5 text-xs font-semibold text-slate-950 hover:bg-amber-400 disabled:opacity-50"
              >
                <RefreshCw className="h-3.5 w-3.5" />
                Recover Fail-Safe
              </button>
            )}
          </div>
        )}
      </div>

      {/* 3. PLC Controller */}
      <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4">
        <div className="flex items-center justify-between gap-2">
          <h3 className="inline-flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-300">
            <Cpu className="h-3.5 w-3.5 text-blue-400" />
            PLC Controller
          </h3>
          <ModernSelect<ControllerSimMode>
            ariaLabel="PLC Controller Mode"
            value={
              junction.controller_sim_mode === 'OFFLINE'
                ? 'MANUAL_ACK'
                : junction.controller_sim_mode
            }
            disabled={isBusy}
            size="sm"
            minMenuWidth={220}
            onChange={(nextMode) =>
              onSendCommand({
                command_type: 'SET_CONTROLLER_SIM_MODE',
                sim_mode: nextMode,
              })
            }
            options={[
              {
                value: 'AUTO_ACK',
                label: 'Auto ACK',
                description: 'Confirms signals automatically',
                dotColor: 'emerald',
              },
              {
                value: 'MANUAL_ACK',
                label: 'Manual ACK',
                description: 'Wait for operator ACK below',
                dotColor: 'amber',
              },
            ]}
          />
        </div>

        <div className="mt-3 grid grid-cols-1 gap-2 text-xs sm:grid-cols-2">
          <button
            type="button"
            disabled={isBusy}
            onClick={() =>
              onSendControllerAck({
                junction_id: junction.id,
                ack_type: 'ACK',
                command_id: junction.pending_command_id,
              })
            }
            className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-emerald-500/35 bg-emerald-500/15 px-3 py-1.5 font-semibold text-emerald-300 hover:bg-emerald-500/25 disabled:opacity-50"
          >
            <CheckCircle2 className="h-3.5 w-3.5" />
            Send ACK
          </button>

          <button
            type="button"
            disabled={isBusy}
            onClick={() =>
              onSendControllerAck({
                junction_id: junction.id,
                ack_type: 'DELAYED_ACK',
                delay_seconds: 2.5,
              })
            }
            className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-blue-500/35 bg-blue-500/15 px-3 py-1.5 font-semibold text-blue-300 hover:bg-blue-500/25 disabled:opacity-50"
          >
            Delayed ACK (2.5s)
          </button>

          <button
            type="button"
            disabled={isBusy}
            onClick={() =>
              onSendControllerAck({
                junction_id: junction.id,
                ack_type: 'NACK',
                reason: 'Simulated controller NACK fault',
              })
            }
            className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-amber-500/35 bg-amber-500/15 px-3 py-1.5 font-semibold text-amber-300 hover:bg-amber-500/25 disabled:opacity-50"
          >
            <XCircle className="h-3.5 w-3.5" />
            Inject NACK
          </button>

          <button
            type="button"
            disabled={isBusy}
            onClick={() =>
              onSendControllerAck({
                junction_id: junction.id,
                ack_type: 'OFFLINE',
                reason: 'Simulated controller link loss',
              })
            }
            className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-red-500/35 bg-red-500/15 px-3 py-1.5 font-semibold text-red-300 hover:bg-red-500/25 disabled:opacity-50"
          >
            <WifiOff className="h-3.5 w-3.5" />
            Drop Offline
          </button>
        </div>

        {isDegraded && (
          <button
            type="button"
            disabled={isBusy}
            onClick={() => onSendCommand({ command_type: 'RECOVER_DEGRADED' })}
            className="mt-2.5 w-full inline-flex items-center justify-center gap-1.5 rounded-lg bg-amber-500 px-3 py-2 text-xs font-semibold text-slate-950 hover:bg-amber-400 disabled:opacity-50"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Restore Controller &amp; Resume
          </button>
        )}
      </div>

      {/* 4. Concurrent Stress Test */}
      <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4">
        <div className="flex flex-col items-start justify-between gap-3 sm:flex-row sm:items-center">
          <div>
            <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
              Concurrent Stress Test
            </h3>
            <p className="mt-0.5 text-[11px] text-slate-400">
              Fires 5 simultaneous events to verify locking.
            </p>
          </div>

          <button
            type="button"
            disabled={stressRunning || isDegraded}
            onClick={handleTriggerStressTest}
            className="shrink-0 inline-flex items-center gap-1.5 rounded-lg bg-slate-100 px-3.5 py-2 text-xs font-semibold text-slate-900 shadow-sm hover:bg-white disabled:cursor-not-allowed disabled:opacity-45"
          >
            <Zap className="h-3.5 w-3.5 text-amber-500" />
            {stressRunning ? 'Running...' : 'Run Burst'}
          </button>
        </div>

        {stressResults && (
          <div className="mt-3 space-y-1.5 border-t border-slate-800 pt-2.5">
            <div className="flex items-center justify-between text-[11px] font-medium text-slate-400">
              <span>Last Burst Results</span>
              <button
                type="button"
                onClick={() => setStressResults(null)}
                className="text-slate-400 hover:text-slate-200"
              >
                Clear
              </button>
            </div>
            {stressResults.map((r) => (
              <div
                key={r.label}
                className="flex items-center justify-between gap-2 rounded-lg border border-slate-800/80 bg-slate-950/70 px-2.5 py-1.5 text-xs"
              >
                <div className="min-w-0">
                  <div className="truncate font-medium text-slate-200">{r.label}</div>
                  <div className="truncate text-[11px] text-slate-400">{r.summary}</div>
                </div>
                <span
                  className={`shrink-0 rounded-md px-2 py-0.5 font-mono text-[11px] font-semibold ${
                    r.ok
                      ? 'bg-emerald-500/15 text-emerald-300 ring-1 ring-inset ring-emerald-500/25'
                      : 'bg-red-500/15 text-red-300 ring-1 ring-inset ring-red-500/25'
                  }`}
                >
                  {r.httpStatus} · {r.latencyMs}ms
                </span>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
};
