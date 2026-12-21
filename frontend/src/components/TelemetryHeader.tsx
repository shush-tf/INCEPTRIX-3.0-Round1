import { ChevronRight, Info, Moon, Shield, Sun } from 'lucide-react';
import type { ThemeMode } from '../types';

export interface TelemetryHeaderProps {
  theme: ThemeMode;
  onToggleTheme: () => void;
  dataSource: 'live' | 'mock';
  lastSyncIso?: string | null;
  activeRingId: string | null;
  activeTypology?: string | null;
  onNavigateHome: () => void;
}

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
  activeRingId,
  activeTypology,
  onNavigateHome,
}: TelemetryHeaderProps) {
  const isMock = dataSource === 'mock';
  const lastSyncLabel = formatLastSyncIST(lastSyncIso);
  const nextThemeLabel = theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode';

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

        {/* Right: Last Sync Timestamp + Accessible Theme Toggle */}
        <div className="flex shrink-0 items-center gap-3">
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
