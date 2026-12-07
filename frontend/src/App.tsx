import React, { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertCircle,
  CheckCircle2,
  Clock,
  ExternalLink,
  Factory,
  Plus,
  RefreshCw,
  Trash2,
  WifiOff,
  X,
} from 'lucide-react';
import {
  API_BASE,
  ApiRequestError,
  createJunction,
  deleteJunction,
  fetchAuditHistory,
  fetchJunction,
  fetchJunctions,
  postControllerAck,
  postJunctionCommand,
  postTelemetryEvent,
  runConcurrentStressTest,
} from './api/client';
import { AuditHistoryTable } from './components/AuditHistoryTable';
import { IntersectionDiagram } from './components/IntersectionDiagram';
import { NewJunctionModal } from './components/NewJunctionModal';
import { OperatorControlPanel } from './components/OperatorControlPanel';
import { ModernSelect } from './components/ui/ModernSelect';
import type { BadgeTone } from './components/ui/ModernSelect';
import { useJunctionSse, useLiveCountdowns } from './hooks/useJunctionRealtime';
import type { Direction, JunctionSnapshot, OperatingMode } from './types/interlock';
import {
  formatControllerStatus,
  formatMode,
  formatPhaseStep,
  formatSimMode,
} from './utils/formatters';

function modeTone(mode: OperatingMode): BadgeTone {
  switch (mode) {
    case 'EMERGENCY':
      return 'rose';
    case 'DEGRADED':
      return 'amber';
    case 'MANUAL':
      return 'blue';
    default:
      return 'emerald';
  }
}

function modeTextStyle(mode: OperatingMode): string {
  switch (mode) {
    case 'EMERGENCY':
      return 'text-rose-400';
    case 'DEGRADED':
      return 'text-red-400';
    case 'MANUAL':
      return 'text-blue-400';
    default:
      return 'text-emerald-400';
  }
}

export const App: React.FC = () => {
  const queryClient = useQueryClient();
  const [selectedJunctionId, setSelectedJunctionId] = useState<string>('junction-a');
  const [modalOpen, setModalOpen] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<{ id: string; name: string } | null>(null);
  const [errorBanner, setErrorBanner] = useState<{ code: string; message: string } | null>(null);
  const [noticeToast, setNoticeToast] = useState<string | null>(null);
  const [historyFilters, setHistoryFilters] = useState({
    event_type: '',
    direction: '',
    mode: '',
  });

  useEffect(() => {
    if (!noticeToast) return;
    const t = window.setTimeout(() => setNoticeToast(null), 4000);
    return () => window.clearTimeout(t);
  }, [noticeToast]);

  const junctionsQuery = useQuery({
    queryKey: ['junctions'],
    queryFn: fetchJunctions,
    refetchInterval: 2000,
    retry: 1,
  });

  useEffect(() => {
    if (junctionsQuery.data && junctionsQuery.data.length > 0) {
      const exists = junctionsQuery.data.some((j) => j.id === selectedJunctionId);
      if (!exists) {
        setSelectedJunctionId(junctionsQuery.data[0].id);
      }
    }
  }, [junctionsQuery.data, selectedJunctionId]);

  const activeJunctionQuery = useQuery({
    queryKey: ['junction', selectedJunctionId],
    queryFn: () => fetchJunction(selectedJunctionId),
    enabled: Boolean(selectedJunctionId),
    refetchInterval: 1000,
    retry: 1,
  });

  const historyQuery = useQuery({
    queryKey: ['history', selectedJunctionId, historyFilters],
    queryFn: () => fetchAuditHistory(selectedJunctionId, historyFilters),
    enabled: Boolean(selectedJunctionId),
    refetchInterval: 1500,
    retry: 1,
  });

  const isBackendOffline =
    (junctionsQuery.isError &&
      junctionsQuery.error instanceof ApiRequestError &&
      junctionsQuery.error.isNetworkOffline) ||
    (activeJunctionQuery.isError &&
      activeJunctionQuery.error instanceof ApiRequestError &&
      activeJunctionQuery.error.isNetworkOffline);

  const streamState = useJunctionSse(selectedJunctionId, isBackendOffline);
  const activeJunction = activeJunctionQuery.data;
  const { phaseRemaining, ackRemaining, manualRemaining } = useLiveCountdowns(activeJunction);

  const handleMutationError = (err: unknown) => {
    if (err instanceof ApiRequestError) {
      setErrorBanner({ code: err.code, message: err.message });
    } else {
      setErrorBanner({ code: 'ERROR', message: String(err) });
    }
  };

  const applySnapshotSafely = (incoming: JunctionSnapshot) => {
    queryClient.setQueryData<JunctionSnapshot>(['junction', incoming.id], (prev) => {
      if (prev && incoming.version < prev.version) return prev;
      return incoming;
    });
    queryClient.setQueryData<JunctionSnapshot[]>(['junctions'], (prev) => {
      if (!prev) return [incoming];
      const idx = prev.findIndex((item) => item.id === incoming.id);
      if (idx === -1) return [...prev, incoming];
      if (incoming.version < prev[idx].version) return prev;
      const copy = [...prev];
      copy[idx] = incoming;
      return copy;
    });
  };

  const refreshJunctionState = (junctionId: string) => {
    queryClient.invalidateQueries({ queryKey: ['history', junctionId] });
  };

  const telemetryMutation = useMutation({
    mutationFn: postTelemetryEvent,
    onMutate: async (vars) => {
      await queryClient.cancelQueries({ queryKey: ['junction', vars.junction_id] });
    },
    onSuccess: (data) => {
      setErrorBanner(null);
      applySnapshotSafely(data.junction);
      refreshJunctionState(data.junction.id);
    },
    onError: handleMutationError,
  });

  const commandMutation = useMutation({
    mutationFn: (vars: Parameters<typeof postJunctionCommand>[1]) =>
      postJunctionCommand(selectedJunctionId, vars),
    onMutate: async () => {
      await queryClient.cancelQueries({ queryKey: ['junction', selectedJunctionId] });
    },
    onSuccess: (data) => {
      setErrorBanner(null);
      applySnapshotSafely(data.junction);
      refreshJunctionState(data.junction.id);
    },
    onError: handleMutationError,
  });

  const ackMutation = useMutation({
    mutationFn: postControllerAck,
    onMutate: async (vars) => {
      await queryClient.cancelQueries({ queryKey: ['junction', vars.junction_id] });
    },
    onSuccess: (data) => {
      setErrorBanner(null);
      applySnapshotSafely(data.junction);
      refreshJunctionState(data.junction.id);
    },
    onError: handleMutationError,
  });

  const createJunctionMutation = useMutation({
    mutationFn: createJunction,
    onMutate: async () => {
      await queryClient.cancelQueries({ queryKey: ['junctions'] });
    },
    onSuccess: (created) => {
      setErrorBanner(null);
      setModalOpen(false);
      applySnapshotSafely(created);
      setSelectedJunctionId(created.id);
      setNoticeToast(`Added ${created.name}.`);
      queryClient.invalidateQueries({ queryKey: ['junctions'] });
    },
    onError: handleMutationError,
  });

  const deleteJunctionMutation = useMutation({
    mutationFn: deleteJunction,
    onMutate: async () => {
      await queryClient.cancelQueries({ queryKey: ['junctions'] });
    },
    onSuccess: (res) => {
      setErrorBanner(null);
      setDeleteTarget(null);
      queryClient.removeQueries({ queryKey: ['junction', res.id] });
      const remaining = (junctionsQuery.data ?? []).filter((j) => j.id !== res.id);
      queryClient.setQueryData<JunctionSnapshot[]>(['junctions'], remaining);
      if (remaining.length > 0) {
        setSelectedJunctionId(remaining[0].id);
      }
      setNoticeToast(`Deleted ${res.name}.`);
      queryClient.invalidateQueries({ queryKey: ['junctions'] });
    },
    onError: (err) => {
      setDeleteTarget(null);
      handleMutationError(err);
    },
  });

  const isAnyMutationPending =
    telemetryMutation.isPending ||
    commandMutation.isPending ||
    ackMutation.isPending ||
    createJunctionMutation.isPending ||
    deleteJunctionMutation.isPending;

  const totalQueued = activeJunction
    ? activeJunction.queues.NORTH +
      activeJunction.queues.SOUTH +
      activeJunction.queues.EAST +
      activeJunction.queues.WEST
    : 0;

  return (
    <div className="min-h-screen bg-industrial-grid text-slate-100">
      {/* Clean Dark Top Navigation */}
      <header className="sticky top-0 z-30 border-b border-slate-800 bg-slate-950/90 backdrop-blur-md">
        <div className="flex w-full flex-wrap items-center justify-between gap-2.5 px-3 py-2.5 sm:px-6 sm:py-3 lg:px-8">
          <div className="flex w-full flex-wrap items-center justify-between gap-2.5 sm:w-auto sm:justify-start sm:gap-3">
            <div className="flex items-center gap-2">
              <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-blue-600 text-white shadow-sm">
                <Factory className="h-4 w-4" />
              </div>
              <span className="text-sm font-semibold tracking-tight text-white sm:text-base">
                Bay Interlock
              </span>
            </div>

            {/* Mobile status & docs pill row */}
            <div className="flex items-center gap-2 sm:hidden">
              <span
                className={`inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-[11px] font-medium ${
                  streamState === 'sse_live'
                    ? 'bg-emerald-500/15 text-emerald-300 ring-1 ring-inset ring-emerald-500/25'
                    : streamState === 'polling_fallback'
                    ? 'bg-amber-500/15 text-amber-300 ring-1 ring-inset ring-amber-500/25'
                    : 'bg-red-500/15 text-red-300 ring-1 ring-inset ring-red-500/25'
                }`}
              >
                <span
                  className={`h-1.5 w-1.5 rounded-full ${
                    streamState === 'sse_live'
                      ? 'bg-emerald-400 animate-pulse'
                      : streamState === 'polling_fallback'
                      ? 'bg-amber-400'
                      : 'bg-red-400'
                  }`}
                />
                {streamState === 'sse_live'
                  ? 'Live'
                  : streamState === 'polling_fallback'
                  ? 'Sync'
                  : 'Off'}
              </span>

              <a
                href={`${API_BASE}/api/docs/`}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1 rounded-lg border border-slate-700/80 bg-slate-900 px-2 py-1 text-[11px] font-medium text-slate-300"
              >
                API
                <ExternalLink className="h-3 w-3" />
              </a>
            </div>

            <div className="hidden h-5 w-px bg-slate-800 sm:block" />

            <div className="flex w-full items-center gap-2 sm:w-auto">
              <ModernSelect
                ariaLabel="Select Junction"
                value={selectedJunctionId}
                size="sm"
                minMenuWidth={240}
                className="min-w-0 flex-1 sm:min-w-[210px] sm:flex-none"
                onChange={(nextId) => {
                  setSelectedJunctionId(nextId);
                  setErrorBanner(null);
                }}
                options={(junctionsQuery.data ?? []).map((j) => {
                  const count =
                    j.queues.NORTH + j.queues.SOUTH + j.queues.EAST + j.queues.WEST;
                  return {
                    value: j.id,
                    label: j.name,
                    description: `${count} waiting · ${formatPhaseStep(j.phase_step)}`,
                    badge: formatMode(j.mode),
                    badgeTone: modeTone(j.mode),
                    dotColor: modeTone(j.mode),
                  };
                })}
              />

              <button
                type="button"
                onClick={() => setModalOpen(true)}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-700/80 bg-slate-900 px-2.5 py-1.5 text-xs font-semibold text-slate-200 hover:bg-slate-800"
              >
                <Plus className="h-3.5 w-3.5 text-blue-400" />
                Add
              </button>

              {(junctionsQuery.data?.length ?? 0) > 1 && activeJunction && (
                <button
                  type="button"
                  disabled={isAnyMutationPending || activeJunction.mode === 'EMERGENCY'}
                  onClick={() =>
                    setDeleteTarget({ id: activeJunction.id, name: activeJunction.name })
                  }
                  title={
                    activeJunction.mode === 'EMERGENCY'
                      ? 'Cannot delete while emergency preemption is active'
                      : `Delete ${activeJunction.name}`
                  }
                  className="inline-flex items-center justify-center rounded-lg border border-slate-700/80 bg-slate-900 p-1.5 text-slate-400 hover:border-red-500/40 hover:bg-red-950/40 hover:text-red-300 disabled:cursor-not-allowed disabled:opacity-40"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              )}
            </div>
          </div>

          <div className="hidden items-center gap-3 text-xs sm:flex">
            <span
              className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 font-medium ${
                streamState === 'sse_live'
                  ? 'bg-emerald-500/15 text-emerald-300 ring-1 ring-inset ring-emerald-500/25'
                  : streamState === 'polling_fallback'
                  ? 'bg-amber-500/15 text-amber-300 ring-1 ring-inset ring-amber-500/25'
                  : 'bg-red-500/15 text-red-300 ring-1 ring-inset ring-red-500/25'
              }`}
            >
              <span
                className={`h-1.5 w-1.5 rounded-full ${
                  streamState === 'sse_live'
                    ? 'bg-emerald-400 animate-pulse'
                    : streamState === 'polling_fallback'
                    ? 'bg-amber-400'
                    : 'bg-red-400'
                }`}
              />
              {streamState === 'sse_live'
                ? 'Live'
                : streamState === 'polling_fallback'
                ? 'Syncing'
                : 'Offline'}
            </span>

            <a
              href={`${API_BASE}/api/docs/`}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1 rounded-lg border border-slate-700/80 bg-slate-900 px-2.5 py-1.5 font-medium text-slate-300 hover:bg-slate-800 hover:text-white"
            >
              API Docs
              <ExternalLink className="h-3 w-3" />
            </a>
          </div>
        </div>
      </header>

      {/* Main Full-Width Workspace */}
      <main className="w-full space-y-4 px-3 py-4 sm:space-y-5 sm:px-6 sm:py-5 lg:px-8">
        {/* Offline Banner */}
        {isBackendOffline && (
          <div className="flex items-center gap-3 rounded-xl border border-red-500/40 bg-red-950/50 px-4 py-3 text-xs text-red-200">
            <WifiOff className="h-4 w-4 shrink-0 text-red-400" />
            <span>
              <strong>Backend offline.</strong> Reconnecting automatically...
            </span>
          </div>
        )}

        {/* Command Rejection Banner */}
        {errorBanner && (
          <div className="flex items-center justify-between gap-3 rounded-xl border border-amber-500/40 bg-amber-950/40 px-4 py-3 text-xs text-amber-200">
            <div className="flex items-center gap-2">
              <AlertCircle className="h-4 w-4 shrink-0 text-amber-400" />
              <span>{errorBanner.message}</span>
            </div>
            <button
              type="button"
              onClick={() => setErrorBanner(null)}
              className="rounded p-1 text-amber-300 hover:bg-amber-900/50"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        )}

        {/* Toast */}
        {noticeToast && (
          <div className="flex items-center justify-between gap-3 rounded-xl border border-blue-500/35 bg-blue-950/40 px-4 py-2.5 text-xs text-blue-200">
            <div className="flex items-center gap-2">
              <CheckCircle2 className="h-4 w-4 shrink-0 text-blue-400" />
              <span>{noticeToast}</span>
            </div>
            <button
              type="button"
              onClick={() => setNoticeToast(null)}
              className="text-blue-300 hover:text-white"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        )}

        {activeJunction ? (
          <>
            {/* Clean 4-Metric Status Row */}
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 sm:gap-4 lg:grid-cols-4">
              <div className="flex items-center justify-between rounded-xl border border-slate-800 bg-slate-900/70 px-4 py-3 sm:py-3.5">
                <div>
                  <div className="text-xs font-medium text-slate-400">Mode</div>
                  <div
                    className={`mt-1 text-base font-semibold sm:text-lg ${modeTextStyle(
                      activeJunction.mode
                    )}`}
                  >
                    {formatMode(activeJunction.mode)}
                  </div>
                  {activeJunction.mode === 'MANUAL' && manualRemaining !== null && (
                    <div className="mt-0.5 text-[11px] text-slate-400">
                      Expires in {manualRemaining.toFixed(0)}s
                    </div>
                  )}
                </div>
                {activeJunction.mode === 'DEGRADED' && (
                  <button
                    type="button"
                    disabled={isAnyMutationPending}
                    onClick={() => commandMutation.mutate({ command_type: 'RECOVER_DEGRADED' })}
                    className="inline-flex items-center gap-1 rounded-lg bg-amber-500 px-2.5 py-1.5 text-xs font-semibold text-slate-950 hover:bg-amber-400"
                  >
                    <RefreshCw className="h-3.5 w-3.5" />
                    Recover
                  </button>
                )}
              </div>

              <div className="rounded-xl border border-slate-800 bg-slate-900/70 px-4 py-3 sm:py-3.5">
                <div className="text-xs font-medium text-slate-400">Active Phase</div>
                <div className="mt-1 flex flex-wrap items-center gap-2">
                  <span className="text-base font-semibold text-white sm:text-lg">
                    {formatPhaseStep(activeJunction.phase_step)}
                  </span>
                  {phaseRemaining !== null && (
                    <span className="inline-flex items-center gap-1 rounded-md bg-slate-800 px-2 py-0.5 font-mono text-xs font-semibold text-slate-200">
                      <Clock className="h-3 w-3 text-blue-400" />
                      {phaseRemaining.toFixed(1)}s
                    </span>
                  )}
                </div>
              </div>

              <div className="rounded-xl border border-slate-800 bg-slate-900/70 px-4 py-3 sm:py-3.5">
                <div className="text-xs font-medium text-slate-400">PLC Controller</div>
                <div className="mt-1 flex flex-wrap items-center gap-2">
                  <span
                    className={`text-base font-semibold sm:text-lg ${
                      activeJunction.controller_status !== 'ONLINE'
                        ? 'text-red-400'
                        : activeJunction.is_state_diverged
                        ? 'text-amber-400'
                        : 'text-emerald-400'
                    }`}
                  >
                    {activeJunction.controller_status !== 'ONLINE'
                      ? formatControllerStatus(activeJunction.controller_status)
                      : activeJunction.is_state_diverged
                      ? 'Pending ACK'
                      : 'Synced'}
                  </span>
                  <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[11px] font-medium text-slate-300">
                    {formatSimMode(activeJunction.controller_sim_mode)}
                  </span>
                </div>
              </div>

              <div className="rounded-xl border border-slate-800 bg-slate-900/70 px-4 py-3 sm:py-3.5">
                <div className="text-xs font-medium text-slate-400">Queue &amp; Scores</div>
                <div className="mt-1 flex flex-wrap items-baseline justify-between gap-2">
                  <span className="text-base font-semibold text-white sm:text-lg">
                    {totalQueued} <span className="text-xs font-normal text-slate-400">waiting</span>
                  </span>
                  <span className="font-mono text-xs text-slate-400">
                    N–S <strong className="text-slate-200">{activeJunction.scores.ns_score.toFixed(0)}</strong> · E–W{' '}
                    <strong className="text-slate-200">{activeJunction.scores.ew_score.toFixed(0)}</strong>
                  </span>
                </div>
              </div>
            </div>

            {/* Main 2-Column Split */}
            <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
              <div className="lg:col-span-7 xl:col-span-8">
                <IntersectionDiagram
                  junction={activeJunction}
                  phaseRemaining={phaseRemaining}
                  ackRemaining={ackRemaining}
                  isBusy={isAnyMutationPending || isBackendOffline}
                  onClearDirection={(dir: Direction) => {
                    const oldest = activeJunction.approach_details[dir].vehicles[0];
                    if (!oldest) return;
                    telemetryMutation.mutate({
                      event_id: `evt-clr-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
                      junction_id: activeJunction.id,
                      direction: dir,
                      event_type: 'VEHICLE_CLEARED',
                      vehicle_id: oldest.vehicle_id,
                      vehicle_type: oldest.vehicle_type,
                      sequence_no: oldest.sequence_no + 1,
                      timestamp: new Date().toISOString(),
                    });
                  }}
                />
              </div>

              <div className="lg:col-span-5 xl:col-span-4">
                <OperatorControlPanel
                  junction={activeJunction}
                  isBusy={isAnyMutationPending || isBackendOffline}
                  onSendTelemetry={async (payload) => {
                    const res = await telemetryMutation.mutateAsync(payload);
                    return { deduplicated: res.deduplicated, status: res.status };
                  }}
                  onSendCommand={async (payload) => {
                    await commandMutation.mutateAsync(payload);
                  }}
                  onSendControllerAck={async (payload) => {
                    await ackMutation.mutateAsync(payload);
                  }}
                  onRunStressTest={async () => {
                    const report = await runConcurrentStressTest(activeJunction.id);
                    refreshJunctionState(activeJunction.id);
                    return report;
                  }}
                  onNotice={(msg) => setNoticeToast(msg)}
                />
              </div>
            </div>
          </>
        ) : (
          <div className="rounded-2xl border border-slate-800 bg-slate-900/60 p-12 text-center text-sm text-slate-400">
            {junctionsQuery.isLoading ? 'Loading junction status...' : 'Connecting to backend...'}
          </div>
        )}

        {/* Filterable Audit History */}
        <AuditHistoryTable
          logs={historyQuery.data ?? []}
          isLoading={historyQuery.isLoading}
          filters={historyFilters}
          onChangeFilters={setHistoryFilters}
        />
      </main>

      <NewJunctionModal
        open={modalOpen}
        isSubmitting={createJunctionMutation.isPending}
        onClose={() => setModalOpen(false)}
        onCreate={async (input) => {
          await createJunctionMutation.mutateAsync(input);
        }}
      />

      {deleteTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/75 p-4 backdrop-blur-sm">
          <div className="w-full max-w-sm rounded-2xl border border-slate-800 bg-slate-900 p-5 shadow-2xl">
            <h3 className="text-base font-semibold text-white">Delete Junction</h3>
            <p className="mt-2 text-xs text-slate-400">
              Are you sure you want to delete <strong className="text-slate-200">{deleteTarget.name}</strong>?
              Its queues and event history will be removed.
            </p>
            <div className="mt-5 flex justify-end gap-2">
              <button
                type="button"
                disabled={deleteJunctionMutation.isPending}
                onClick={() => setDeleteTarget(null)}
                className="rounded-lg border border-slate-700 bg-slate-800 px-3.5 py-2 text-xs font-semibold text-slate-200 hover:bg-slate-700"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={deleteJunctionMutation.isPending}
                onClick={() => deleteJunctionMutation.mutate(deleteTarget.id)}
                className="rounded-lg bg-red-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-red-500 disabled:opacity-50"
              >
                {deleteJunctionMutation.isPending ? 'Deleting...' : 'Delete'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

export default App;
