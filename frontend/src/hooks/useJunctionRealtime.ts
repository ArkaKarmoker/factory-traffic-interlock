import { useEffect, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { API_BASE } from '../api/client';
import type { JunctionSnapshot } from '../types/interlock';

export type StreamConnectionState = 'sse_live' | 'polling_fallback' | 'offline';

export function useJunctionSse(
  junctionId: string | null,
  isQueryOffline: boolean
): StreamConnectionState {
  const queryClient = useQueryClient();
  const [sseConnected, setSseConnected] = useState(false);

  useEffect(() => {
    if (!junctionId) return;

    let es: EventSource | null = null;
    let closed = false;

    const connect = () => {
      if (closed) return;
      es = new EventSource(`${API_BASE}/api/junctions/${encodeURIComponent(junctionId)}/stream`);

      const handlePayload = (evt: MessageEvent) => {
        try {
          const snapshot = JSON.parse(evt.data) as JunctionSnapshot;
          setSseConnected(true);
          queryClient.setQueryData<JunctionSnapshot>(['junction', junctionId], (prev) => {
            if (prev && snapshot.version < prev.version) return prev;
            return snapshot;
          });
          queryClient.setQueryData<JunctionSnapshot[]>(['junctions'], (prev) => {
            if (!prev) return [snapshot];
            const idx = prev.findIndex((item) => item.id === snapshot.id);
            if (idx === -1) return [...prev, snapshot];
            if (snapshot.version < prev[idx].version) return prev;
            const copy = [...prev];
            copy[idx] = snapshot;
            return copy;
          });
          queryClient.invalidateQueries({ queryKey: ['history', junctionId] });
        } catch {
          // Ignore malformed keepalive frames
        }
      };

      es.addEventListener('snapshot', handlePayload);
      es.addEventListener('update', handlePayload);
      es.onopen = () => setSseConnected(true);
      es.onerror = () => {
        setSseConnected(false);
      };
    };

    connect();

    return () => {
      closed = true;
      setSseConnected(false);
      if (es) {
        es.close();
      }
    };
  }, [junctionId, queryClient]);

  if (isQueryOffline) return 'offline';
  return sseConnected ? 'sse_live' : 'polling_fallback';
}

export function useLiveCountdowns(junction: JunctionSnapshot | undefined) {
  const [nowMs, setNowMs] = useState(() => Date.now());

  useEffect(() => {
    const id = window.setInterval(() => setNowMs(Date.now()), 100);
    return () => window.clearInterval(id);
  }, []);

  if (!junction) {
    return {
      phaseRemaining: null,
      ackRemaining: null,
      manualRemaining: null,
    };
  }

  const serverMs = Date.parse(junction.server_timestamp);
  const clientAtFetchEstimate = nowMs;
  const calc = (isoTarget: string | null): number | null => {
    if (!isoTarget) return null;
    const targetMs = Date.parse(isoTarget);
    if (Number.isNaN(targetMs)) return null;
    // Use direct UTC wall-clock difference if clocks are close, bounded >= 0
    const diffSec = (targetMs - clientAtFetchEstimate) / 1000;
    if (!Number.isNaN(serverMs) && Math.abs(serverMs - clientAtFetchEstimate) > 60_000) {
      return junction.timers.phase_remaining_seconds;
    }
    return Math.max(0, Number(diffSec.toFixed(1)));
  };

  return {
    phaseRemaining: calc(junction.timers.phase_deadline_at),
    ackRemaining: calc(junction.timers.ack_deadline_at),
    manualRemaining: calc(junction.timers.manual_override_expires_at),
  };
}
