import React, { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Check, ChevronDown } from 'lucide-react';

export type BadgeTone = 'emerald' | 'amber' | 'rose' | 'blue' | 'indigo' | 'slate';

export interface ModernSelectOption<T extends string | number = string> {
  value: T;
  label: string;
  description?: string;
  badge?: string;
  badgeTone?: BadgeTone;
  dotColor?: BadgeTone;
}

interface ModernSelectProps<T extends string | number = string> {
  value: T;
  onChange: (value: T) => void;
  options: ModernSelectOption<T>[];
  disabled?: boolean;
  size?: 'sm' | 'md';
  minMenuWidth?: number;
  ariaLabel?: string;
  icon?: React.ReactNode;
  className?: string;
}

const DOT_STYLES: Record<BadgeTone, string> = {
  emerald: 'bg-emerald-400',
  amber: 'bg-amber-400',
  rose: 'bg-rose-400',
  blue: 'bg-blue-400',
  indigo: 'bg-indigo-400',
  slate: 'bg-slate-400',
};

const BADGE_STYLES: Record<BadgeTone, string> = {
  emerald: 'bg-emerald-500/15 text-emerald-300 ring-1 ring-inset ring-emerald-500/25',
  amber: 'bg-amber-500/15 text-amber-300 ring-1 ring-inset ring-amber-500/25',
  rose: 'bg-rose-500/15 text-rose-300 ring-1 ring-inset ring-rose-500/25',
  blue: 'bg-blue-500/15 text-blue-300 ring-1 ring-inset ring-blue-500/25',
  indigo: 'bg-indigo-500/15 text-indigo-300 ring-1 ring-inset ring-indigo-500/25',
  slate: 'bg-slate-800 text-slate-300 ring-1 ring-inset ring-slate-700',
};

export function ModernSelect<T extends string | number = string>({
  value,
  onChange,
  options,
  disabled = false,
  size = 'md',
  minMenuWidth = 190,
  ariaLabel,
  icon,
  className = '',
}: ModernSelectProps<T>) {
  const [open, setOpen] = useState(false);
  const [highlightedIdx, setHighlightedIdx] = useState<number>(() =>
    Math.max(
      0,
      options.findIndex((o) => o.value === value)
    )
  );
  const [coords, setCoords] = useState<{
    top: number;
    left: number;
    width: number;
    maxHeight: number;
  }>({ top: 0, left: 0, width: minMenuWidth, maxHeight: 280 });

  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const menuRef = useRef<HTMLDivElement | null>(null);

  const selectedOption = options.find((o) => o.value === value) ?? options[0];

  const updatePosition = useCallback(() => {
    const el = triggerRef.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    const viewportW = window.innerWidth;
    const viewportH = window.innerHeight;
    const menuWidth = Math.min(Math.max(rect.width, minMenuWidth), viewportW - 24);

    let left = rect.left;
    if (left + menuWidth > viewportW - 12) {
      left = Math.max(12, viewportW - menuWidth - 12);
    }

    const estimatedHeight = Math.min(300, options.length * 42 + 12);
    const spaceBelow = viewportH - rect.bottom - 12;
    const spaceAbove = rect.top - 12;

    if (spaceBelow >= estimatedHeight || spaceBelow >= spaceAbove) {
      setCoords({
        top: rect.bottom + 6,
        left,
        width: menuWidth,
        maxHeight: Math.max(140, Math.min(300, spaceBelow)),
      });
    } else {
      const actualH = Math.max(140, Math.min(300, spaceAbove));
      setCoords({
        top: Math.max(12, rect.top - Math.min(estimatedHeight, actualH) - 6),
        left,
        width: menuWidth,
        maxHeight: actualH,
      });
    }
  }, [minMenuWidth, options.length]);

  useLayoutEffect(() => {
    if (open) {
      updatePosition();
      const currentIdx = options.findIndex((o) => o.value === value);
      setHighlightedIdx(currentIdx >= 0 ? currentIdx : 0);
    }
  }, [open, options, updatePosition, value]);

  useEffect(() => {
    if (!open) return;

    const handlePointerDown = (e: MouseEvent) => {
      const target = e.target as Node;
      if (
        triggerRef.current &&
        !triggerRef.current.contains(target) &&
        menuRef.current &&
        !menuRef.current.contains(target)
      ) {
        setOpen(false);
      }
    };

    const handleScrollOrResize = (e: Event) => {
      if (menuRef.current && e.target instanceof Node && menuRef.current.contains(e.target)) {
        return;
      }
      updatePosition();
    };

    window.addEventListener('mousedown', handlePointerDown);
    window.addEventListener('resize', handleScrollOrResize);
    window.addEventListener('scroll', handleScrollOrResize, true);
    return () => {
      window.removeEventListener('mousedown', handlePointerDown);
      window.removeEventListener('resize', handleScrollOrResize);
      window.removeEventListener('scroll', handleScrollOrResize, true);
    };
  }, [open, updatePosition]);

  const handleKeyDown = (e: React.KeyboardEvent<HTMLButtonElement>) => {
    if (disabled) return;

    if (!open) {
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp' || e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        setOpen(true);
      }
      return;
    }

    if (e.key === 'Escape') {
      e.preventDefault();
      setOpen(false);
      triggerRef.current?.focus();
    } else if (e.key === 'ArrowDown') {
      e.preventDefault();
      setHighlightedIdx((prev) => (prev + 1) % options.length);
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      setHighlightedIdx((prev) => (prev - 1 + options.length) % options.length);
    } else if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      const chosen = options[highlightedIdx];
      if (chosen) {
        onChange(chosen.value);
        setOpen(false);
      }
    }
  };

  const sizeClasses =
    size === 'sm'
      ? 'px-2.5 py-1.5 text-xs rounded-lg gap-1.5'
      : 'px-3 py-2 text-sm rounded-lg gap-2';

  return (
    <>
      <button
        ref={triggerRef}
        type="button"
        role="combobox"
        aria-expanded={open}
        aria-haspopup="listbox"
        aria-label={ariaLabel}
        disabled={disabled}
        onClick={() => !disabled && setOpen((prev) => !prev)}
        onKeyDown={handleKeyDown}
        className={`group inline-flex items-center justify-between border bg-slate-900 font-medium transition-all duration-150 select-none ${sizeClasses} ${
          open
            ? 'border-blue-500 text-white ring-2 ring-blue-500/20'
            : 'border-slate-700/80 text-slate-100 hover:border-slate-600 hover:bg-slate-800/80'
        } disabled:cursor-not-allowed disabled:opacity-50 ${className}`}
      >
        <span className="flex min-w-0 items-center gap-2 truncate">
          {icon && <span className="shrink-0 text-slate-400">{icon}</span>}
          {selectedOption?.dotColor && (
            <span
              className={`h-2 w-2 shrink-0 rounded-full ${DOT_STYLES[selectedOption.dotColor]}`}
            />
          )}
          <span className="truncate">{selectedOption?.label ?? 'Select...'}</span>
          {selectedOption?.badge && (
            <span
              className={`shrink-0 rounded-md px-1.5 py-0.5 text-[10px] font-semibold leading-none ${
                BADGE_STYLES[selectedOption.badgeTone ?? 'slate']
              }`}
            >
              {selectedOption.badge}
            </span>
          )}
        </span>

        <ChevronDown
          className={`h-4 w-4 shrink-0 text-slate-400 transition-transform duration-150 group-hover:text-slate-200 ${
            open ? 'rotate-180 text-blue-400' : ''
          }`}
        />
      </button>

      {open &&
        createPortal(
          <div
            ref={menuRef}
            role="listbox"
            style={{
              position: 'fixed',
              top: coords.top,
              left: coords.left,
              width: coords.width,
              maxHeight: coords.maxHeight,
            }}
            className="animate-dropdown-in z-[100] overflow-y-auto rounded-xl border border-slate-700/90 bg-slate-900/95 p-1.5 shadow-2xl shadow-black/60 backdrop-blur-xl ring-1 ring-white/5"
          >
            {options.map((opt, idx) => {
              const isSelected = opt.value === value;
              const isHighlighted = idx === highlightedIdx;
              return (
                <button
                  key={String(opt.value)}
                  type="button"
                  role="option"
                  aria-selected={isSelected}
                  onMouseEnter={() => setHighlightedIdx(idx)}
                  onClick={() => {
                    onChange(opt.value);
                    setOpen(false);
                    triggerRef.current?.focus();
                  }}
                  className={`flex w-full items-center justify-between gap-2.5 rounded-lg px-2.5 py-2 text-left text-xs transition-colors ${
                    isSelected
                      ? 'bg-blue-500/15 text-blue-100'
                      : isHighlighted
                      ? 'bg-slate-800 text-white'
                      : 'text-slate-300 hover:bg-slate-800/70'
                  }`}
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2">
                      {opt.dotColor && (
                        <span
                          className={`h-2 w-2 shrink-0 rounded-full ${DOT_STYLES[opt.dotColor]}`}
                        />
                      )}
                      <span className={`truncate ${isSelected ? 'font-semibold' : 'font-medium'}`}>
                        {opt.label}
                      </span>
                    </div>
                    {opt.description && (
                      <div className="mt-0.5 truncate text-[11px] text-slate-400">
                        {opt.description}
                      </div>
                    )}
                  </div>

                  <div className="flex shrink-0 items-center gap-2">
                    {opt.badge && (
                      <span
                        className={`rounded-md px-1.5 py-0.5 text-[10px] font-semibold leading-none ${
                          BADGE_STYLES[opt.badgeTone ?? 'slate']
                        }`}
                      >
                        {opt.badge}
                      </span>
                    )}
                    <span className="flex h-4 w-4 items-center justify-center">
                      {isSelected && <Check className="h-3.5 w-3.5 text-blue-400" />}
                    </span>
                  </div>
                </button>
              );
            })}
          </div>,
          document.body
        )}
    </>
  );
}
