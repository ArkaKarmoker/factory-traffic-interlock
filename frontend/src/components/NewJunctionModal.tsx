import React, { useState } from 'react';
import { Plus, X } from 'lucide-react';
import type { ControllerSimMode } from '../types/interlock';
import { ModernSelect } from './ui/ModernSelect';

interface NewJunctionModalProps {
  open: boolean;
  isSubmitting: boolean;
  onClose: () => void;
  onCreate: (input: {
    name: string;
    description: string;
    controller_sim_mode: ControllerSimMode;
    yellow_seconds: number;
    all_red_seconds: number;
  }) => Promise<void>;
}

export const NewJunctionModal: React.FC<NewJunctionModalProps> = ({
  open,
  isSubmitting,
  onClose,
  onCreate,
}) => {
  const [name, setName] = useState('Junction B');
  const [description, setDescription] = useState('East packaging & loading corridor');
  const [simMode, setSimMode] = useState<ControllerSimMode>('AUTO_ACK');
  const [yellowSec, setYellowSec] = useState(5);
  const [allRedSec, setAllRedSec] = useState(2);

  if (!open) return null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    await onCreate({
      name: name.trim(),
      description: description.trim(),
      controller_sim_mode: simMode,
      yellow_seconds: yellowSec,
      all_red_seconds: allRedSec,
    });
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/75 p-4 backdrop-blur-sm">
      <div className="w-full max-w-md rounded-2xl border border-slate-800 bg-slate-900 p-6 shadow-2xl">
        <div className="flex items-center justify-between border-b border-slate-800 pb-3.5">
          <h3 className="text-base font-semibold text-white">Add Junction</h3>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1 text-slate-400 hover:bg-slate-800 hover:text-white"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="mt-4 space-y-4 text-xs">
          <div>
            <label className="block font-medium text-slate-300">Name</label>
            <input
              type="text"
              required
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="e.g., Junction B"
              className="mt-1.5 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-500/20"
            />
          </div>

          <div>
            <label className="block font-medium text-slate-300">Location / Notes</label>
            <input
              type="text"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              className="mt-1.5 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-500/20"
            />
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block font-medium text-slate-300">Yellow Clearance (s)</label>
              <input
                type="number"
                min={1}
                max={20}
                step={0.5}
                value={yellowSec}
                onChange={(e) => setYellowSec(Number(e.target.value))}
                className="mt-1.5 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-sm text-white focus:border-blue-500 focus:outline-none"
              />
            </div>
            <div>
              <label className="block font-medium text-slate-300">All-Red Buffer (s)</label>
              <input
                type="number"
                min={1}
                max={20}
                step={0.5}
                value={allRedSec}
                onChange={(e) => setAllRedSec(Number(e.target.value))}
                className="mt-1.5 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-sm text-white focus:border-blue-500 focus:outline-none"
              />
            </div>
          </div>

          <div>
            <label className="mb-1.5 block font-medium text-slate-300">PLC Controller Mode</label>
            <ModernSelect<ControllerSimMode>
              ariaLabel="Initial PLC Mode"
              value={simMode}
              onChange={setSimMode}
              className="w-full"
              minMenuWidth={300}
              options={[
                {
                  value: 'AUTO_ACK',
                  label: 'Auto ACK',
                  description: 'Automatically confirms signal changes',
                  dotColor: 'emerald',
                },
                {
                  value: 'MANUAL_ACK',
                  label: 'Manual ACK',
                  description: 'Holds pending state until operator sends ACK',
                  dotColor: 'amber',
                },
              ]}
            />
          </div>

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg border border-slate-700 bg-slate-800 px-4 py-2 text-xs font-semibold text-slate-200 hover:bg-slate-700"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isSubmitting}
              className="inline-flex items-center gap-1.5 rounded-lg bg-blue-600 px-4 py-2 text-xs font-semibold text-white shadow-sm hover:bg-blue-500 disabled:opacity-50"
            >
              <Plus className="h-3.5 w-3.5" />
              {isSubmitting ? 'Creating...' : 'Create Junction'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
