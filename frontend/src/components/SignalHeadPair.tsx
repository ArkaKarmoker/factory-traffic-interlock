import React from 'react';
import type { SignalColor } from '../types/interlock';

interface SignalHeadPairProps {
  desired: SignalColor;
  actual: SignalColor;
}

function Lamp({ color, active }: { color: SignalColor; active: boolean }) {
  const styles: Record<SignalColor, string> = {
    RED: active
      ? 'bg-red-500 shadow-[0_0_10px_rgba(239,68,68,0.85)]'
      : 'bg-slate-800',
    YELLOW: active
      ? 'bg-amber-400 shadow-[0_0_10px_rgba(251,191,36,0.9)]'
      : 'bg-slate-800',
    GREEN: active
      ? 'bg-emerald-400 shadow-[0_0_10px_rgba(52,211,153,0.9)]'
      : 'bg-slate-800',
  };

  return <span className={`block h-3 w-3 rounded-full transition-all duration-200 ${styles[color]}`} />;
}

export const SignalHeadPair: React.FC<SignalHeadPairProps> = ({ desired, actual }) => {
  const diverged = desired !== actual;

  return (
    <div
      className={`inline-flex items-center gap-2 rounded-xl border px-2 py-1.5 transition-colors ${
        diverged
          ? 'border-amber-500/60 bg-amber-950/30'
          : 'border-slate-800 bg-slate-950/70'
      }`}
      title={
        diverged
          ? `Desired: ${desired} · Actual PLC: ${actual} (Awaiting confirmation)`
          : `Synced: ${actual}`
      }
    >
      <div className="flex flex-col items-center gap-1">
        <span className="text-[9px] font-semibold uppercase tracking-wide text-slate-400">
          Des
        </span>
        <div className="flex flex-col gap-1 rounded-md border border-slate-800 bg-slate-950 p-1.5">
          <Lamp color="RED" active={desired === 'RED'} />
          <Lamp color="YELLOW" active={desired === 'YELLOW'} />
          <Lamp color="GREEN" active={desired === 'GREEN'} />
        </div>
      </div>

      <div className="flex flex-col items-center gap-1">
        <span className="text-[9px] font-semibold uppercase tracking-wide text-slate-200">
          Act
        </span>
        <div className="flex flex-col gap-1 rounded-md border border-slate-800 bg-slate-950 p-1.5">
          <Lamp color="RED" active={actual === 'RED'} />
          <Lamp color="YELLOW" active={actual === 'YELLOW'} />
          <Lamp color="GREEN" active={actual === 'GREEN'} />
        </div>
      </div>
    </div>
  );
};
