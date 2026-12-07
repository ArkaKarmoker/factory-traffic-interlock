import React, { useState } from 'react';
import { ChevronDown, ChevronRight, History } from 'lucide-react';
import type { AuditLogEntry } from '../types/interlock';
import {
  formatActor,
  formatDirection,
  formatEventType,
  formatMode,
} from '../utils/formatters';
import { ModernSelect } from './ui/ModernSelect';

interface AuditHistoryTableProps {
  logs: AuditLogEntry[];
  isLoading: boolean;
  filters: {
    event_type: string;
    direction: string;
    mode: string;
  };
  onChangeFilters: (next: { event_type: string; direction: string; mode: string }) => void;
}

const EVENT_TYPE_OPTIONS = [
  'VEHICLE_ARRIVED',
  'VEHICLE_CLEARED',
  'SIGNAL_COMMAND_ISSUED',
  'CONTROLLER_ACKED',
  'CONTROLLER_DELAYED_ACK_SCHEDULED',
  'EMERGENCY_PREEMPTION_ACTIVATED',
  'EMERGENCY_PREEMPTED_MANUAL',
  'EMERGENCY_CLEARED_RETURN_AUTO',
  'MANUAL_GREEN_REQUESTED',
  'MANUAL_OVERRIDE_SUPERSEDED',
  'MANUAL_OVERRIDE_EXPIRED',
  'RETURNED_TO_AUTOMATIC',
  'ENTERED_DEGRADED_FAIL_SAFE',
  'DEGRADED_RECOVERED',
  'STALE_SEQUENCE_IGNORED',
  'UNMATCHED_CLEAR_CLAMPED',
  'CRASH_RECOVERY_INSPECTED',
];

function modeBadgeStyle(mode: string): string {
  switch (mode) {
    case 'EMERGENCY':
      return 'bg-rose-500/15 text-rose-300 ring-1 ring-inset ring-rose-500/25';
    case 'DEGRADED':
      return 'bg-red-500/15 text-red-300 ring-1 ring-inset ring-red-500/25';
    case 'MANUAL':
      return 'bg-blue-500/15 text-blue-300 ring-1 ring-inset ring-blue-500/25';
    default:
      return 'bg-emerald-500/15 text-emerald-300 ring-1 ring-inset ring-emerald-500/25';
  }
}

export const AuditHistoryTable: React.FC<AuditHistoryTableProps> = ({
  logs,
  isLoading,
  filters,
  onChangeFilters,
}) => {
  const [expandedId, setExpandedId] = useState<number | null>(null);

  return (
    <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800 pb-4">
        <div className="flex items-center gap-2.5">
          <History className="h-4 w-4 text-slate-400" />
          <h3 className="text-sm font-semibold text-white">Event &amp; Audit History</h3>
          <span className="rounded-full bg-slate-800 px-2.5 py-0.5 text-xs font-medium text-slate-300">
            {logs.length}
          </span>
        </div>

        <div className="grid w-full grid-cols-1 gap-2 sm:flex sm:w-auto sm:flex-wrap sm:items-center">
          <ModernSelect
            ariaLabel="Filter by Event"
            value={filters.event_type}
            size="sm"
            minMenuWidth={220}
            className="w-full sm:w-auto sm:min-w-[165px]"
            onChange={(val) => onChangeFilters({ ...filters, event_type: val })}
            options={[
              { value: '', label: 'All Events' },
              ...EVENT_TYPE_OPTIONS.map((et) => ({
                value: et,
                label: formatEventType(et),
              })),
            ]}
          />

          <div className="grid grid-cols-2 gap-2 sm:flex sm:items-center">
            <ModernSelect
              ariaLabel="Filter by Direction"
              value={filters.direction}
              size="sm"
              minMenuWidth={150}
              className="w-full sm:w-auto sm:min-w-[130px]"
              onChange={(val) => onChangeFilters({ ...filters, direction: val })}
              options={[
                { value: '', label: 'All Directions' },
                { value: 'NORTH', label: 'North', badge: 'N–S', badgeTone: 'blue' },
                { value: 'SOUTH', label: 'South', badge: 'N–S', badgeTone: 'blue' },
                { value: 'EAST', label: 'East', badge: 'E–W', badgeTone: 'indigo' },
                { value: 'WEST', label: 'West', badge: 'E–W', badgeTone: 'indigo' },
              ]}
            />

            <ModernSelect
              ariaLabel="Filter by Mode"
              value={filters.mode}
              size="sm"
              minMenuWidth={160}
              className="w-full sm:w-auto sm:min-w-[130px]"
              onChange={(val) => onChangeFilters({ ...filters, mode: val })}
              options={[
                { value: '', label: 'All Modes' },
                { value: 'AUTOMATIC', label: 'Automatic', dotColor: 'emerald' },
                { value: 'MANUAL', label: 'Manual', dotColor: 'blue' },
                { value: 'EMERGENCY', label: 'Emergency', dotColor: 'rose' },
                { value: 'DEGRADED', label: 'Fail-Safe', dotColor: 'amber' },
              ]}
            />
          </div>

          {(filters.event_type || filters.direction || filters.mode) && (
            <button
              type="button"
              onClick={() => onChangeFilters({ event_type: '', direction: '', mode: '' })}
              className="justify-self-start rounded-lg px-2.5 py-1.5 text-xs font-medium text-blue-400 hover:bg-blue-500/10"
            >
              Reset
            </button>
          )}
        </div>
      </div>

      <div className="mt-3 max-h-[420px] overflow-x-auto overflow-y-auto">
        {isLoading && logs.length === 0 ? (
          <div className="py-10 text-center text-xs text-slate-400">Loading history...</div>
        ) : logs.length === 0 ? (
          <div className="py-10 text-center text-xs text-slate-500">
            No events match the selected filters.
          </div>
        ) : (
          <>
            {/* Mobile & Tablet Card List (zero horizontal overflow below 1024px) */}
            <div className="space-y-2 lg:hidden">
              {logs.map((row) => {
                const isExpanded = expandedId === row.id;
                return (
                  <div
                    key={row.id}
                    onClick={() => setExpandedId(isExpanded ? null : row.id)}
                    className="cursor-pointer rounded-xl border border-slate-800 bg-slate-950/60 p-3 text-xs transition-colors hover:bg-slate-800/40"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="flex items-center gap-1.5 font-medium text-slate-100">
                        {isExpanded ? (
                          <ChevronDown className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                        ) : (
                          <ChevronRight className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                        )}
                        <span>{formatEventType(row.event_type)}</span>
                      </div>
                      <span className="shrink-0 font-mono text-[11px] text-slate-400">
                        {new Date(row.created_at).toLocaleTimeString()}
                      </span>
                    </div>

                    <div className="mt-2 flex flex-wrap items-center gap-1.5">
                      <span
                        className={`inline-block rounded-md px-2 py-0.5 text-[11px] font-medium ${modeBadgeStyle(
                          row.mode
                        )}`}
                      >
                        {formatMode(row.mode)}
                      </span>
                      {row.direction && (
                        <span className="rounded-md bg-slate-800 px-2 py-0.5 text-[11px] text-slate-300">
                          {formatDirection(row.direction)}
                        </span>
                      )}
                      <span className="rounded-md bg-slate-800/70 px-2 py-0.5 text-[11px] text-slate-400">
                        {formatActor(row.actor)}
                      </span>
                    </div>

                    <p className="mt-2 text-slate-300">{row.message}</p>

                    {isExpanded && (
                      <div className="mt-3 space-y-2.5 border-t border-slate-800 pt-2.5 font-mono text-[11px]">
                        <div>
                          <div className="mb-1 font-sans text-[11px] font-medium text-slate-400">
                            State Before
                          </div>
                          <pre className="max-h-36 overflow-auto rounded-lg border border-slate-800 bg-slate-900 p-2.5 text-slate-300">
                            {JSON.stringify(row.before_state, null, 2)}
                          </pre>
                        </div>
                        <div>
                          <div className="mb-1 font-sans text-[11px] font-medium text-blue-400">
                            State After
                          </div>
                          <pre className="max-h-36 overflow-auto rounded-lg border border-blue-500/25 bg-slate-900 p-2.5 text-slate-200">
                            {JSON.stringify(row.after_state, null, 2)}
                          </pre>
                        </div>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>

            {/* Desktop Table */}
            <table className="hidden w-full border-collapse text-left text-xs lg:table">
            <thead className="sticky top-0 bg-slate-950/95 text-[11px] font-semibold uppercase tracking-wide text-slate-400 backdrop-blur-sm">
              <tr>
                <th className="w-7 px-2 py-2.5" />
                <th className="px-3 py-2.5">Time</th>
                <th className="px-3 py-2.5">Event</th>
                <th className="px-3 py-2.5">Mode</th>
                <th className="px-3 py-2.5">Direction</th>
                <th className="px-3 py-2.5">Source</th>
                <th className="px-3 py-2.5">Summary</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {logs.map((row) => {
                const isExpanded = expandedId === row.id;
                return (
                  <React.Fragment key={row.id}>
                    <tr
                      onClick={() => setExpandedId(isExpanded ? null : row.id)}
                      className="cursor-pointer transition-colors hover:bg-slate-800/50"
                    >
                      <td className="px-2 py-2.5 text-slate-500">
                        {isExpanded ? (
                          <ChevronDown className="h-3.5 w-3.5" />
                        ) : (
                          <ChevronRight className="h-3.5 w-3.5" />
                        )}
                      </td>
                      <td className="whitespace-nowrap px-3 py-2.5 font-mono text-[11px] text-slate-400">
                        {new Date(row.created_at).toLocaleTimeString()}
                      </td>
                      <td className="whitespace-nowrap px-3 py-2.5 font-medium text-slate-100">
                        {formatEventType(row.event_type)}
                      </td>
                      <td className="whitespace-nowrap px-3 py-2.5">
                        <span
                          className={`inline-block rounded-md px-2 py-0.5 text-[11px] font-medium ${modeBadgeStyle(
                            row.mode
                          )}`}
                        >
                          {formatMode(row.mode)}
                        </span>
                      </td>
                      <td className="whitespace-nowrap px-3 py-2.5 text-slate-300">
                        {formatDirection(row.direction)}
                      </td>
                      <td className="whitespace-nowrap px-3 py-2.5 text-slate-400">
                        {formatActor(row.actor)}
                      </td>
                      <td className="px-3 py-2.5 text-slate-200">{row.message}</td>
                    </tr>
                    {isExpanded && (
                      <tr className="bg-slate-950/70">
                        <td colSpan={7} className="p-4">
                          <div className="grid grid-cols-1 gap-4 font-mono text-[11px] md:grid-cols-2">
                            <div>
                              <div className="mb-1.5 font-sans text-[11px] font-medium text-slate-400">
                                State Before
                              </div>
                              <pre className="max-h-44 overflow-auto rounded-lg border border-slate-800 bg-slate-900 p-3 text-slate-300">
                                {JSON.stringify(row.before_state, null, 2)}
                              </pre>
                            </div>
                            <div>
                              <div className="mb-1.5 font-sans text-[11px] font-medium text-blue-400">
                                State After
                              </div>
                              <pre className="max-h-44 overflow-auto rounded-lg border border-blue-500/25 bg-slate-900 p-3 text-slate-200">
                                {JSON.stringify(row.after_state, null, 2)}
                              </pre>
                            </div>
                          </div>
                        </td>
                      </tr>
                    )}
                  </React.Fragment>
                );
              })}
            </tbody>
          </table>
          </>
        )}
      </div>
    </div>
  );
};
