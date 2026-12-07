import React from 'react';
import { AlertTriangle, Clock, ShieldAlert, Siren } from 'lucide-react';
import type { Direction, JunctionSnapshot, VehicleType } from '../types/interlock';
import { formatDirection, formatPhaseStep, formatVehicleType } from '../utils/formatters';
import { SignalHeadPair } from './SignalHeadPair';

interface IntersectionDiagramProps {
  junction: JunctionSnapshot;
  phaseRemaining: number | null;
  ackRemaining: number | null;
  isBusy?: boolean;
  onClearDirection?: (direction: Direction) => void;
}

const VEHICLE_CHIP_STYLES: Record<VehicleType, string> = {
  EMERGENCY: 'bg-rose-500/15 text-rose-300 ring-1 ring-inset ring-rose-500/30 font-semibold',
  TRUCK: 'bg-amber-500/15 text-amber-300 ring-1 ring-inset ring-amber-500/25',
  FORKLIFT: 'bg-blue-500/15 text-blue-300 ring-1 ring-inset ring-blue-500/25',
  EMPLOYEE_VEHICLE: 'bg-slate-800 text-slate-300 ring-1 ring-inset ring-slate-700',
};

function ApproachCard({
  direction,
  junction,
  isBusy,
  onClearDirection,
}: {
  direction: Direction;
  junction: JunctionSnapshot;
  isBusy?: boolean;
  onClearDirection?: (direction: Direction) => void;
}) {
  const detail = junction.approach_details[direction];
  const score = junction.scores.directions[direction];
  const desired = junction.desired_signals[direction];
  const actual = junction.actual_signals[direction];
  const hasEmergency = detail.by_type.EMERGENCY > 0;
  const diverged = desired !== actual;

  const activeTypes = (
    ['EMERGENCY', 'TRUCK', 'FORKLIFT', 'EMPLOYEE_VEHICLE'] as VehicleType[]
  ).filter((vt) => detail.by_type[vt] > 0);

  return (
    <div
      className={`flex flex-col justify-between rounded-xl border bg-slate-900/90 p-3.5 transition-all ${
        hasEmergency
          ? 'border-rose-500/60 ring-1 ring-rose-500/30'
          : diverged
          ? 'border-amber-500/60 ring-1 ring-amber-500/25'
          : actual === 'GREEN'
          ? 'border-emerald-500/40'
          : actual === 'YELLOW'
          ? 'border-amber-500/40'
          : 'border-slate-800'
      }`}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <span className="text-sm font-semibold text-white">
              {formatDirection(direction)}
            </span>
            {diverged && (
              <span className="rounded bg-amber-500/20 px-1.5 py-0.5 text-[10px] font-semibold text-amber-300">
                Pending
              </span>
            )}
          </div>

          <div className="mt-1.5 flex items-baseline gap-1.5">
            <span className="font-mono text-2xl font-bold tracking-tight text-white">
              {detail.total}
            </span>
            <span className="text-xs text-slate-400">
              {detail.total === 1 ? 'vehicle' : 'vehicles'}
            </span>
          </div>
        </div>

        <SignalHeadPair desired={desired} actual={actual} />
      </div>

      <div className="mt-3 min-h-[24px]">
        {activeTypes.length > 0 ? (
          <div className="flex flex-wrap gap-1.5">
            {activeTypes.map((vt) => (
              <span
                key={vt}
                className={`inline-flex items-center rounded-md px-2 py-0.5 text-[11px] ${VEHICLE_CHIP_STYLES[vt]}`}
              >
                {detail.by_type[vt]} {formatVehicleType(vt)}
              </span>
            ))}
          </div>
        ) : (
          <span className="text-xs text-slate-500">Lane clear</span>
        )}
      </div>

      <div className="mt-3 flex items-center justify-between gap-2 border-t border-slate-800/80 pt-2 text-[11px] text-slate-400">
        <span className="truncate">
          {detail.total > 0 ? (
            <>
              Wait{' '}
              <span className="font-mono font-medium text-slate-200">
                {score.oldest_wait_seconds}s
              </span>
              {score.starvation_bonus > 0 && (
                <span className="ml-1.5 rounded bg-violet-500/20 px-1.5 py-0.5 text-[10px] font-medium text-violet-300">
                  Priority Boost
                </span>
              )}
            </>
          ) : (
            'Idle'
          )}
        </span>
        <div className="flex shrink-0 items-center gap-2">
          <span className="font-mono text-slate-400">Score {score.total_score}</span>
          {detail.total > 0 && onClearDirection && (
            <button
              type="button"
              disabled={isBusy}
              onClick={() => onClearDirection(direction)}
              className="rounded-md border border-slate-700 bg-slate-800 px-2 py-0.5 text-[11px] font-medium text-slate-200 hover:bg-slate-700 disabled:opacity-50"
            >
              Clear
            </button>
          )}
        </div>
      </div>
    </div>
  );
}

export const IntersectionDiagram: React.FC<IntersectionDiagramProps> = ({
  junction,
  phaseRemaining,
  ackRemaining,
  isBusy,
  onClearDirection,
}) => {
  const nsGreen =
    junction.actual_signals.NORTH === 'GREEN' || junction.actual_signals.SOUTH === 'GREEN';
  const ewGreen =
    junction.actual_signals.EAST === 'GREEN' || junction.actual_signals.WEST === 'GREEN';
  const nsYellow =
    junction.actual_signals.NORTH === 'YELLOW' || junction.actual_signals.SOUTH === 'YELLOW';
  const ewYellow =
    junction.actual_signals.EAST === 'YELLOW' || junction.actual_signals.WEST === 'YELLOW';

  return (
    <div className="flex h-full flex-col rounded-2xl border border-slate-800 bg-slate-900/70 p-4 sm:p-5">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800 pb-4">
        <div>
          <h2 className="text-base font-semibold text-white">{junction.name}</h2>
          {junction.description && (
            <p className="mt-0.5 text-xs text-slate-400">{junction.description}</p>
          )}
        </div>

        <div className="flex items-center gap-3 text-xs text-slate-400">
          <span className="inline-flex items-center gap-1.5">
            <span className="font-semibold text-slate-300">Des</span> Engine
          </span>
          <span className="text-slate-700">·</span>
          <span className="inline-flex items-center gap-1.5">
            <span className="font-semibold text-white">Act</span> PLC Actual
          </span>
        </div>
      </div>

      {/* Contextual Safety Alerts */}
      {junction.mode === 'DEGRADED' && (
        <div className="mt-4 flex items-start gap-2.5 rounded-xl border border-red-500/40 bg-red-950/40 px-3.5 py-2.5 text-xs text-red-200">
          <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-red-400" />
          <div>
            <span className="font-semibold text-red-100">Fail-Safe Active (All-Red): </span>
            {junction.degraded_reason || 'PLC verification failed.'}
          </div>
        </div>
      )}

      {junction.mode === 'EMERGENCY' && (
        <div className="mt-4 flex items-center gap-2.5 rounded-xl border border-rose-500/40 bg-rose-950/40 px-3.5 py-2.5 text-xs text-rose-200">
          <Siren className="h-4 w-4 shrink-0 text-rose-400 animate-pulse" />
          <div>
            <span className="font-semibold text-rose-100">Emergency Preemption: </span>
            Prioritizing{' '}
            <strong>{junction.emergency_target_axis === 'NS' ? 'North–South' : 'East–West'}</strong>{' '}
            corridor.
          </div>
        </div>
      )}

      {junction.is_state_diverged && junction.mode !== 'DEGRADED' && (
        <div className="mt-4 flex items-center gap-2.5 rounded-xl border border-amber-500/40 bg-amber-950/35 px-3.5 py-2.5 text-xs text-amber-200">
          <AlertTriangle className="h-4 w-4 shrink-0 text-amber-400" />
          <span>
            Waiting for PLC confirmation
            {ackRemaining !== null ? ` (${ackRemaining.toFixed(1)}s before fail-safe)` : ''}
          </span>
        </div>
      )}

      {/* Cross-Shaped 4-Way Intersection Layout */}
      <div className="my-4 grid flex-1 grid-cols-1 gap-3 sm:my-5 sm:gap-4 md:grid-cols-3 md:items-center">
        <div className="hidden md:block" />
        <ApproachCard direction="NORTH" junction={junction} isBusy={isBusy} onClearDirection={onClearDirection} />
        <div className="hidden md:block" />

        <ApproachCard direction="WEST" junction={junction} isBusy={isBusy} onClearDirection={onClearDirection} />

        <div className="order-first relative flex min-h-[140px] flex-col items-center justify-center overflow-hidden rounded-2xl border border-slate-800 bg-slate-950 p-4 md:order-none md:min-h-[196px]">
          <div
            className={`absolute inset-y-0 w-16 transition-colors duration-300 ${
              nsGreen
                ? 'bg-emerald-500/15 border-x border-emerald-500/40'
                : nsYellow
                ? 'bg-amber-500/15 border-x border-amber-500/40'
                : 'bg-slate-900/90 border-x border-dashed border-slate-800'
            }`}
          />
          <div
            className={`absolute inset-x-0 h-16 transition-colors duration-300 ${
              ewGreen
                ? 'bg-emerald-500/15 border-y border-emerald-500/40'
                : ewYellow
                ? 'bg-amber-500/15 border-y border-amber-500/40'
                : 'bg-slate-900/90 border-y border-dashed border-slate-800'
            }`}
          />

          <div className="relative z-10 flex flex-col items-center rounded-xl border border-slate-700/80 bg-slate-900/95 px-4 py-2.5 text-center shadow-lg backdrop-blur-sm">
            <span className="text-[11px] font-medium text-slate-400">Current Phase</span>
            <span className="mt-0.5 text-sm font-semibold text-white">
              {formatPhaseStep(junction.phase_step)}
            </span>
            {phaseRemaining !== null && (
              <span className="mt-1 inline-flex items-center gap-1 rounded-full bg-slate-800 px-2.5 py-0.5 font-mono text-xs font-semibold text-slate-200">
                <Clock className="h-3 w-3 text-blue-400" />
                {phaseRemaining.toFixed(1)}s
              </span>
            )}
          </div>
        </div>

        <ApproachCard direction="EAST" junction={junction} isBusy={isBusy} onClearDirection={onClearDirection} />

        <div className="hidden md:block" />
        <ApproachCard direction="SOUTH" junction={junction} isBusy={isBusy} onClearDirection={onClearDirection} />
        <div className="hidden md:block" />
      </div>

      {/* Subtle Timing Footer */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-800 pt-3 text-xs text-slate-400">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
          <span>
            Yellow <strong className="font-mono text-slate-200">{junction.config.yellow_seconds}s</strong>
          </span>
          <span>
            All-Red <strong className="font-mono text-slate-200">{junction.config.all_red_seconds}s</strong>
          </span>
          <span>
            ACK Timeout <strong className="font-mono text-slate-200">{junction.config.ack_timeout_seconds}s</strong>
          </span>
        </div>
        <span className="font-mono text-[11px] text-slate-500">Rev {junction.version}</span>
      </div>
    </div>
  );
};
