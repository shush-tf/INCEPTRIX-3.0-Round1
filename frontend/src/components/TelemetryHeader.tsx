import { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  ChevronRight,
  Info,
  Loader2,
  Moon,
  RefreshCw,
  Settings2,
  Shield,
  Shuffle,
  Sun,
  X,
} from 'lucide-react';
import type { SimulateResponse, SimulationStage, ThemeMode } from '../types';
import { fetchSimulationStatus, triggerSimulation } from '../lib/api';

export interface TelemetryHeaderProps {
  theme: ThemeMode;
  onToggleTheme: () => void;
  dataSource: 'live' | 'mock';
  lastSyncIso?: string | null;
  currentSeed: number;
  onSimulationComplete: (result: SimulateResponse) => void;
  activeRingId: string | null;
  activeTypology?: string | null;
  onNavigateHome: () => void;
}

const PROGRESS_STEPS: Array<{ key: SimulationStage; label: string }> = [
  { key: 'generating_data', label: 'Generating data' },
  { key: 'running_pulsegraph', label: 'Running PulseGraph' },
  { key: 'scoring', label: 'Scoring...' },
];

function formatLastSyncIST(iso?: string | null): string | null {
  if (!iso) return null;
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return null;
  try {
    const time = new Intl.DateTimeFormat('en-IN', {
      hour: '2-digit',
      minute: '2-digit',
      hour12: false,
      timeZone: 'Asia/Kolkata',
    }).format(date);
    return `Last sync: ${time} IST`;
  } catch {
    return null;
  }
}

export function TelemetryHeader({
  theme,
  onToggleTheme,
  dataSource,
  lastSyncIso,
  currentSeed,
  onSimulationComplete,
  activeRingId,
  activeTypology,
  onNavigateHome,
}: TelemetryHeaderProps) {
  const isMock = dataSource === 'mock';
  const lastSyncLabel = formatLastSyncIST(lastSyncIso);
  const nextThemeLabel = theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode';

  const [popoverOpen, setPopoverOpen] = useState(false);
  const [seedInput, setSeedInput] = useState<string>(String(currentSeed));
  const [confirmStep, setConfirmStep] = useState(false);
  const [isRunning, setIsRunning] = useState(false);
  const [stage, setStage] = useState<SimulationStage>('idle');
  const [simError, setSimError] = useState<string | null>(null);
  const [lastResult, setLastResult] = useState<SimulateResponse | null>(null);

  const popoverRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!popoverOpen) {
      setSeedInput(String(currentSeed));
    }
  }, [currentSeed, popoverOpen]);

  // Close popover on outside click or Escape (disabled while actively regenerating)
  useEffect(() => {
    if (!popoverOpen) return;
    const handlePointerDown = (ev: MouseEvent) => {
      if (isRunning) return;
      if (popoverRef.current && !popoverRef.current.contains(ev.target as Node)) {
        setPopoverOpen(false);
        setConfirmStep(false);
      }
    };
    const handleKeyDown = (ev: KeyboardEvent) => {
      if (ev.key === 'Escape' && !isRunning) {
        setPopoverOpen(false);
        setConfirmStep(false);
      }
    };
    document.addEventListener('mousedown', handlePointerDown);
    document.addEventListener('keydown', handleKeyDown);
    return () => {
      document.removeEventListener('mousedown', handlePointerDown);
      document.removeEventListener('keydown', handleKeyDown);
    };
  }, [popoverOpen, isRunning]);

  // Poll backend stage while simulation is running
  useEffect(() => {
    if (!isRunning) return;
    let active = true;
    const timer = window.setInterval(() => {
      fetchSimulationStatus()
        .then((status) => {
          if (active && status.running && status.stage) {
            setStage(status.stage);
          }
        })
        .catch(() => {
          // ignore transient poll errors during busy subprocess
        });
    }, 1200);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [isRunning]);

  const parsedSeed = Number.parseInt(seedInput, 10);
  const seedValid = Number.isInteger(parsedSeed) && parsedSeed >= 0 && parsedSeed <= 2_147_483_647;

  const handleRandomSeed = () => {
    const next = Math.floor(Math.random() * 999_999) + 1;
    setSeedInput(String(next));
    setConfirmStep(false);
    setSimError(null);
    setLastResult(null);
  };

  const handleConfirmRegenerate = async () => {
    if (!seedValid || isRunning) return;
    setConfirmStep(false);
    setSimError(null);
    setLastResult(null);
    setIsRunning(true);
    setStage('generating_data');

    try {
      const result = await triggerSimulation(parsedSeed);
      setStage('idle');
      setLastResult(result);
      onSimulationComplete(result);
    } catch (err) {
      setStage('error');
      setSimError(err instanceof Error ? err.message : 'Regeneration failed');
    } finally {
      setIsRunning(false);
    }
  };

  const activeStepIdx = PROGRESS_STEPS.findIndex((s) => s.key === stage);

  return (
    <header className="sticky top-0 z-40 w-full border-b border-[var(--border-subtle)] bg-[var(--bg-surface)] pt-[env(safe-area-inset-top)]">
      <div className="mx-auto flex min-h-14 max-w-[1440px] items-center justify-between gap-4 px-4 py-2 sm:px-6">
        {/* Left: Clean Brand + Semantic Breadcrumb Nav */}
        <div className="flex min-w-0 items-center gap-3">
          <button
            type="button"
            onClick={onNavigateHome}
            className="flex shrink-0 items-center gap-2.5 rounded-md py-1 pr-1 text-left transition-opacity hover:opacity-85"
            aria-label="Go to Alert Triage Queue"
          >
            <span
              className="flex h-7 w-7 items-center justify-center rounded-md bg-[var(--accent-solid)] text-white"
              aria-hidden="true"
            >
              <Shield className="h-4 w-4" strokeWidth={2} />
            </span>
            <span className="truncate text-sm font-semibold tracking-tight text-[var(--text-primary)] sm:text-[15px]">
              FT-04 Forensic Ledger
            </span>
          </button>

          <nav
            aria-label="Breadcrumb"
            className="hidden min-w-0 items-center gap-1.5 text-sm text-[var(--text-muted)] md:flex"
          >
            <ChevronRight className="h-4 w-4 shrink-0 text-[var(--text-muted)]" strokeWidth={1.5} aria-hidden="true" />
            {activeRingId ? (
              <>
                <button
                  type="button"
                  onClick={onNavigateHome}
                  className="rounded px-1.5 py-0.5 text-sm text-[var(--text-secondary)] transition-colors hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
                >
                  Alerts
                </button>
                <ChevronRight className="h-4 w-4 shrink-0 text-[var(--text-muted)]" strokeWidth={1.5} aria-hidden="true" />
                <span className="font-mono-num text-sm font-medium text-[var(--text-primary)]">
                  {activeRingId}
                </span>
                {activeTypology && (
                  <span className="truncate rounded border border-[var(--border-subtle)] bg-[var(--bg-subtle)] px-2 py-0.5 text-xs font-medium text-[var(--text-secondary)]">
                    {activeTypology.replace(/_/g, ' ')}
                  </span>
                )}
              </>
            ) : (
              <span className="font-medium text-[var(--text-secondary)]" aria-current="page">
                Alert Triage Queue
              </span>
            )}
          </nav>
        </div>

        {/* Right: Last Sync Timestamp + Subtle Seed Settings Popover + Theme Toggle */}
        <div className="flex shrink-0 items-center gap-2.5">
          {isMock ? (
            <span
              className="inline-flex items-center gap-1.5 rounded-full border border-[var(--warning-border)] bg-[var(--warning-bg)] px-2.5 py-1 text-xs font-medium text-[var(--warning)]"
              title="Live pipeline outputs are not loaded; displaying sample fixture data."
            >
              <Info className="h-3.5 w-3.5 shrink-0" strokeWidth={1.75} aria-hidden="true" />
              <span className="hidden sm:inline">MOCK FALLBACK</span>
              <span className="sm:hidden">MOCK</span>
            </span>
          ) : (
            lastSyncLabel && (
              <span className="font-mono-num hidden text-xs text-[var(--text-muted)] sm:inline">
                {lastSyncLabel}
              </span>
            )
          )}

          {/* Subtle collapsed Seed Settings popover trigger */}
          <div className="relative" ref={popoverRef}>
            <button
              type="button"
              onClick={() => {
                if (popoverOpen && isRunning) return;
                setPopoverOpen((open) => !open);
                setConfirmStep(false);
                setSimError(null);
              }}
              aria-expanded={popoverOpen}
              aria-haspopup="dialog"
              aria-label="Dataset seed settings"
              title="Dataset simulation seed settings"
              className="btn-ghost font-mono-num h-8 gap-1.5 rounded-md px-2 text-xs text-[var(--text-muted)] hover:text-[var(--text-primary)]"
            >
              {isRunning ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin text-[var(--accent)]" strokeWidth={2} aria-hidden="true" />
              ) : (
                <Settings2 className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
              )}
              <span className="hidden md:inline">Seed: {currentSeed}</span>
            </button>

            {popoverOpen && (
              <div
                role="dialog"
                aria-label="Synthetic dataset seed controls"
                className="overlay-panel absolute right-0 top-10 z-50 w-80 rounded-lg border border-[var(--border-ui)] bg-[var(--bg-surface)] p-4 shadow-lg"
              >
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <h3 className="text-xs font-semibold uppercase tracking-wide text-[var(--text-primary)]">
                      Dataset Seed Control
                    </h3>
                    <p className="mt-0.5 text-xs text-[var(--text-muted)]">
                      Regenerates synthetic ledger, rings, and scores (~45s).
                    </p>
                  </div>
                  <button
                    type="button"
                    disabled={isRunning}
                    onClick={() => {
                      setPopoverOpen(false);
                      setConfirmStep(false);
                    }}
                    className="btn-ghost h-6 w-6 rounded p-0 text-[var(--text-muted)] disabled:opacity-40"
                    aria-label="Close seed settings"
                  >
                    <X className="h-3.5 w-3.5" strokeWidth={1.75} />
                  </button>
                </div>

                <div className="mt-3 flex items-center gap-2">
                  <label htmlFor="sim-seed-input" className="sr-only">
                    Numeric random seed
                  </label>
                  <input
                    id="sim-seed-input"
                    type="number"
                    min={0}
                    max={2147483647}
                    step={1}
                    disabled={isRunning}
                    value={seedInput}
                    onChange={(e) => {
                      setSeedInput(e.target.value);
                      setConfirmStep(false);
                      setSimError(null);
                      setLastResult(null);
                    }}
                    className="font-mono-num h-8 flex-1 rounded-md border border-[var(--border-ui)] bg-[var(--bg-canvas)] px-2.5 text-xs text-[var(--text-primary)] focus:border-[var(--accent)] focus:outline-none disabled:opacity-50"
                  />
                  <button
                    type="button"
                    disabled={isRunning}
                    onClick={handleRandomSeed}
                    className="btn-ghost h-8 shrink-0 gap-1.5 rounded-md border border-[var(--border-ui)] px-2.5 text-xs text-[var(--text-secondary)] hover:text-[var(--text-primary)] disabled:opacity-50"
                    title="Pick a random seed"
                  >
                    <Shuffle className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                    <span>Random</span>
                  </button>
                </div>

                {!seedValid && (
                  <p className="mt-1.5 text-xs text-[var(--danger)]">
                    Enter an integer between 0 and 2,147,483,647.
                  </p>
                )}

                {/* Progress / Two-step confirmation */}
                {isRunning ? (
                  <div className="mt-3 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-subtle)] p-2.5">
                    <div className="flex items-center gap-2 text-xs font-medium text-[var(--text-primary)]">
                      <Loader2 className="h-3.5 w-3.5 animate-spin text-[var(--accent)]" strokeWidth={2} />
                      <span>
                        {PROGRESS_STEPS[Math.max(0, activeStepIdx)]?.label ?? 'Generating data'}
                      </span>
                    </div>
                    <div className="mt-2 flex items-center gap-1 text-[11px] text-[var(--text-muted)]">
                      {PROGRESS_STEPS.map((step, i) => {
                        const isDone = activeStepIdx > i;
                        const isCurrent = activeStepIdx === i || (activeStepIdx === -1 && i === 0);
                        return (
                          <span key={step.key} className="inline-flex items-center gap-1">
                            <span
                              className={
                                isCurrent
                                  ? 'font-semibold text-[var(--accent)]'
                                  : isDone
                                    ? 'text-[var(--success)]'
                                    : 'text-[var(--text-muted)]'
                              }
                            >
                              {step.label}
                            </span>
                            {i < PROGRESS_STEPS.length - 1 && <span aria-hidden="true">→</span>}
                          </span>
                        );
                      })}
                    </div>
                  </div>
                ) : confirmStep ? (
                  <div className="mt-3 rounded-md border border-[var(--warning-border)] bg-[var(--warning-bg)] p-2.5">
                    <div className="flex items-start gap-2 text-xs text-[var(--warning)]">
                      <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" strokeWidth={2} aria-hidden="true" />
                      <span>
                        Confirm overwrite? This replaces active <span className="font-mono-num">data/</span> outputs using seed{' '}
                        <span className="font-mono-num font-semibold">{parsedSeed}</span>.
                      </span>
                    </div>
                    <div className="mt-2.5 flex items-center justify-end gap-2">
                      <button
                        type="button"
                        onClick={() => setConfirmStep(false)}
                        className="btn-ghost h-7 rounded px-2.5 text-xs text-[var(--text-secondary)]"
                      >
                        Cancel
                      </button>
                      <button
                        type="button"
                        onClick={() => void handleConfirmRegenerate()}
                        className="inline-flex h-7 items-center gap-1.5 rounded bg-[var(--danger-bar)] px-2.5 text-xs font-semibold text-white transition-opacity hover:opacity-90"
                      >
                        <RefreshCw className="h-3 w-3" strokeWidth={2} aria-hidden="true" />
                        <span>Confirm Overwrite</span>
                      </button>
                    </div>
                  </div>
                ) : (
                  <div className="mt-3 flex items-center justify-between gap-2">
                    <span className="text-[11px] text-[var(--text-muted)]">
                      Two-step confirmation required
                    </span>
                    <button
                      type="button"
                      disabled={!seedValid}
                      onClick={() => setConfirmStep(true)}
                      className="inline-flex h-8 items-center gap-1.5 rounded-md border border-[var(--border-ui)] bg-[var(--bg-subtle)] px-3 text-xs font-medium text-[var(--text-primary)] transition-colors hover:bg-[var(--bg-hover)] disabled:opacity-40"
                    >
                      <RefreshCw className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                      <span>Regenerate Data</span>
                    </button>
                  </div>
                )}

                {simError && (
                  <div className="mt-2.5 rounded border border-[var(--danger-border)] bg-[var(--danger-bg)] px-2.5 py-2 text-xs text-[var(--danger)]">
                    {simError}
                  </div>
                )}

                {lastResult && !isRunning && (
                  <div className="mt-2.5 flex items-start gap-2 rounded border border-[var(--success-border)] bg-[var(--success-bg)] px-2.5 py-2 text-xs text-[var(--success)]">
                    <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0" strokeWidth={2} aria-hidden="true" />
                    <span>
                      Seed <span className="font-mono-num font-semibold">{lastResult.seed}</span> complete:{' '}
                      <span className="font-mono-num">{lastResult.ring_count}</span> rings (
                      <span className="font-mono-num">{lastResult.cycle_ring_count}</span> cycles) in{' '}
                      <span className="font-mono-num">{lastResult.elapsed_sec}s</span>.
                    </span>
                  </div>
                )}
              </div>
            )}
          </div>

          <button
            type="button"
            onClick={onToggleTheme}
            className="btn-ghost h-9 w-9 rounded-md p-0"
            aria-label={nextThemeLabel}
            title={nextThemeLabel}
          >
            {theme === 'dark' ? (
              <Sun className="h-[18px] w-[18px]" strokeWidth={1.75} aria-hidden="true" />
            ) : (
              <Moon className="h-[18px] w-[18px]" strokeWidth={1.75} aria-hidden="true" />
            )}
          </button>
        </div>
      </div>
    </header>
  );
}
