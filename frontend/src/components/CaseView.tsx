import { useEffect, useState } from 'react';
import {
  AlertOctagon,
  ArrowLeft,
  Box,
  Building2,
  EyeOff,
  FileOutput,
  Layers,
  Loader2,
  Repeat2,
} from 'lucide-react';
import type { RingDetail, ThemeMode } from '../types';
import type { ViewportProfile } from '../lib/useViewportProfile';
import {
  formatDwell,
  formatINR,
  formatPercent,
  formatTypologyLabel,
  getBankAccent,
} from '../lib/format';
import { ActionBandBadge } from './ActionBandBadge';
import { SwimlaneTSG } from './SwimlaneTSG';
import { FundFlowTable } from './FundFlowTable';
import { ShapPanel } from './ShapPanel';
import { LienCalculator } from './LienCalculator';
import { ExportModal } from './ExportModal';

export interface CaseViewProps {
  ring: RingDetail | null;
  loading: boolean;
  error: string | null;
  siloBank: string | null;
  onSelectSiloBank: (bankId: string | null) => void;
  onBack: () => void;
  theme: ThemeMode;
  viewport: ViewportProfile;
}

export function CaseView({
  ring,
  loading,
  error,
  siloBank,
  onSelectSiloBank,
  onBack,
  theme,
  viewport,
}: CaseViewProps) {
  const [tsgMode, setTsgMode] = useState<'2d' | '3d'>('2d');
  const [selectedAccountId, setSelectedAccountId] = useState<string | null>(null);
  const [selectedEdgeId, setSelectedEdgeId] = useState<string | null>(null);
  const [exportOpen, setExportOpen] = useState(false);

  useEffect(() => {
    setSelectedAccountId(null);
    setSelectedEdgeId(null);
  }, [ring?.ring_id]);

  if (loading && !ring) {
    return (
      <div className="mx-auto flex min-h-[55vh] max-w-[1440px] flex-col items-center justify-center gap-3 px-4">
        <Loader2 className="h-6 w-6 animate-spin text-[var(--text-muted)]" strokeWidth={1.75} aria-hidden="true" />
        <p className="text-sm text-[var(--text-secondary)]">Loading case dossier...</p>
      </div>
    );
  }

  if (error || !ring) {
    return (
      <div className="mx-auto max-w-[1440px] px-4 py-10 sm:px-6">
        <div className="card-surface p-6">
          <p className="text-sm text-[var(--danger)]">
            {error || 'Unable to load ring investigation dossier.'}
          </p>
          <button type="button" onClick={onBack} className="btn-secondary mt-4 h-9 px-3">
            <ArrowLeft className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
            <span>Back to triage queue</span>
          </button>
        </div>
      </div>
    );
  }

  const hiddenFlow = Math.max(
    0,
    ring.silo_context.total_flow_inr - ring.silo_context.visible_flow_inr,
  );

  return (
    <main className="mx-auto max-w-[1440px] px-4 pb-24 pt-6 sm:px-6 md:pb-12">
      {/* Case Header Card */}
      <div className="card-surface mb-5 p-4 sm:p-5">
        <div className="flex flex-col justify-between gap-4 lg:flex-row lg:items-start">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2.5">
              <button
                type="button"
                onClick={onBack}
                className="btn-ghost -ml-2 h-8 px-2 text-xs text-[var(--text-secondary)]"
              >
                <ArrowLeft className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                <span>Back to queue</span>
              </button>
            </div>

            <div className="mt-2 flex flex-wrap items-center gap-2.5">
              <h1 className="font-mono-num text-2xl font-semibold tracking-tight text-[var(--text-primary)]">
                {ring.ring_id}
              </h1>
              <span className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-subtle)] px-2 py-0.5 text-xs font-medium text-[var(--text-secondary)]">
                {formatTypologyLabel(ring.typology)}
              </span>
              <span className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-subtle)] px-2 py-0.5 text-xs text-[var(--text-secondary)]">
                Cluster <span className="font-mono-num">{ring.community_id}</span>
              </span>
              <ActionBandBadge band={ring.ring_metrics.action_band} />
              {ring.cycle_flags.length > 0 && (
                <span className="inline-flex items-center gap-1 rounded-md border border-[var(--danger-border)] bg-[var(--danger-bg)] px-2 py-0.5 text-xs font-medium text-[var(--danger)]">
                  <Repeat2 className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                  <span>{ring.cycle_flags.length} cycle flag</span>
                </span>
              )}
            </div>

            <div className="mt-3 flex flex-wrap items-center gap-x-6 gap-y-1.5 text-sm text-[var(--text-secondary)]">
              <span>
                Disputed flow:{' '}
                <strong className="font-mono-num font-semibold text-[var(--text-primary)]">
                  {formatINR(ring.ring_metrics.disputed_flow_inr)}
                </strong>
              </span>
              <span>
                Median dwell:{' '}
                <strong className="font-mono-num font-semibold text-[var(--text-primary)]">
                  {formatDwell(ring.ring_metrics.median_dwell_time_sec)}
                </strong>
              </span>
              <span>
                Max taint:{' '}
                <strong className="font-mono-num font-semibold text-[var(--danger)]">
                  {formatPercent(ring.ring_metrics.max_taint_share)}
                </strong>
              </span>
              <span>
                Risk score:{' '}
                <strong className="font-mono-num font-semibold text-[var(--text-primary)]">
                  {ring.ring_metrics.risk_score.toFixed(2)}
                </strong>
              </span>
            </div>
          </div>

          <div className="flex shrink-0 items-center gap-2">
            {loading && (
              <Loader2 className="h-4 w-4 animate-spin text-[var(--text-muted)]" strokeWidth={1.75} aria-hidden="true" />
            )}
            <button
              type="button"
              onClick={() => setExportOpen(true)}
              className="btn-primary h-9 px-3.5"
            >
              <FileOutput className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
              <span>Export SAR</span>
            </button>
          </div>
        </div>

        {/* Single-Bank Silo Mode Selector */}
        <div
          className="mt-4 flex flex-wrap items-center gap-1.5 border-t border-[var(--border-subtle)] pt-3.5"
          role="group"
          aria-label="Single-bank visibility lens"
        >
          <span className="mr-1.5 inline-flex items-center gap-1.5 text-xs font-medium text-[var(--text-secondary)]">
            <Building2 className="h-3.5 w-3.5 text-[var(--text-muted)]" strokeWidth={1.75} aria-hidden="true" />
            <span>Visibility lens:</span>
          </span>

          <button
            type="button"
            aria-pressed={siloBank === null}
            onClick={() => onSelectSiloBank(null)}
            className={`pill-toggle ${siloBank === null ? 'pill-toggle-active' : ''}`}
          >
            All banks (Unified)
          </button>

          {ring.all_banks.map((bank) => {
            const active = siloBank === bank;
            return (
              <button
                key={bank}
                type="button"
                aria-pressed={active}
                onClick={() => onSelectSiloBank(bank)}
                className={`pill-toggle ${active ? 'pill-toggle-active' : ''}`}
              >
                <span
                  className="h-1.5 w-1.5 rounded-full"
                  style={{ backgroundColor: getBankAccent(bank) }}
                  aria-hidden="true"
                />
                <span>{bank.replace('BANK_', 'Bank ')} only</span>
              </button>
            );
          })}
        </div>
      </div>

      {/* Silo Blind-Spot Banner */}
      {ring.silo_context.active && (
        <div
          role="status"
          className="mb-5 flex flex-col justify-between gap-4 rounded-lg border border-[var(--danger-border)] bg-[var(--danger-bg)] p-4 md:flex-row md:items-center"
        >
          <div className="flex items-start gap-3">
            <EyeOff className="mt-0.5 h-5 w-5 shrink-0 text-[var(--danger)]" strokeWidth={1.75} aria-hidden="true" />
            <div>
              <div className="text-sm font-semibold text-[var(--danger)]">
                Single-bank blind spot ({ring.silo_context.silo_bank?.replace('BANK_', 'Bank ')})
              </div>
              <p className="mt-0.5 text-xs text-[var(--text-primary)]">
                Viewing this ring from one bank hides transfers between external banks beyond 1-hop stubs and breaks round-trip cycle visibility.
              </p>
            </div>
          </div>

          <div className="grid shrink-0 grid-cols-3 gap-2 text-xs">
            <div className="rounded-md border border-[var(--danger-border)] bg-[var(--bg-surface)] px-3 py-2">
              <div className="text-[var(--text-muted)]">Visible transfers</div>
              <div className="font-mono-num mt-0.5 text-sm font-semibold text-[var(--text-primary)]">
                {ring.silo_context.visible_edges} / {ring.silo_context.total_edges}
              </div>
            </div>
            <div className="rounded-md border border-[var(--danger-border)] bg-[var(--bg-surface)] px-3 py-2">
              <div className="text-[var(--text-muted)]">Hidden flow</div>
              <div className="font-mono-num mt-0.5 text-sm font-semibold text-[var(--danger)]">
                {formatINR(hiddenFlow)}
              </div>
            </div>
            <div className="rounded-md border border-[var(--danger-border)] bg-[var(--bg-surface)] px-3 py-2">
              <div className="text-[var(--text-muted)]">Visibility loss</div>
              <div className="font-mono-num mt-0.5 text-sm font-semibold text-[var(--danger)]">
                {ring.silo_context.visibility_loss_pct.toFixed(1)}%
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Cycle Flag Banner */}
      {!ring.silo_context.active && ring.cycle_flags.length > 0 && (
        <div className="mb-5 flex items-start gap-3 rounded-lg border border-[var(--danger-border)] bg-[var(--bg-surface)] p-4">
          <AlertOctagon className="mt-0.5 h-4 w-4 shrink-0 text-[var(--danger)]" strokeWidth={1.75} aria-hidden="true" />
          <div className="space-y-1">
            <div className="text-sm font-semibold text-[var(--danger)]">
              Round-trip cycle detected ({ring.cycle_flags.length})
            </div>
            {ring.cycle_flags.map((cf) => (
              <div key={cf.cycle_id} className="text-xs text-[var(--text-secondary)]">
                <span className="font-mono-num font-semibold text-[var(--text-primary)]">{cf.cycle_id}</span>: {cf.summary}
                {cf.path.length > 0 && (
                  <span className="font-mono-num ml-1.5 text-[var(--text-muted)]">
                    ({cf.path.join(' → ')})
                  </span>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Investigation Sections */}
      <div className="space-y-5">
        <SwimlaneTSG
          ring={ring}
          theme={theme}
          mode={tsgMode}
          onModeChange={setTsgMode}
          selectedAccountId={selectedAccountId}
          selectedEdgeId={selectedEdgeId}
          onSelectAccount={(accId) =>
            setSelectedAccountId((prev) => (prev === accId ? null : accId))
          }
          onSelectEdge={(txId) =>
            setSelectedEdgeId((prev) => (prev === txId ? null : txId))
          }
          viewport={viewport}
        />

        <FundFlowTable
          edges={ring.edges}
          selectedEdgeId={selectedEdgeId}
          selectedAccountId={selectedAccountId}
          onSelectEdge={(txId) =>
            setSelectedEdgeId((prev) => (prev === txId ? null : txId))
          }
        />

        <div className="grid grid-cols-1 gap-5 xl:grid-cols-12">
          <div className="xl:col-span-5">
            <ShapPanel
              ringId={ring.ring_id}
              ringRiskScore={ring.ring_metrics.risk_score}
              ringShapReasons={ring.top_shap_reasons}
              accounts={ring.accounts}
              selectedAccountId={selectedAccountId}
              onSelectAccount={setSelectedAccountId}
            />
          </div>
          <div className="xl:col-span-7">
            <LienCalculator
              accounts={ring.accounts}
              selectedAccountId={selectedAccountId}
              onSelectAccount={(accId) =>
                setSelectedAccountId((prev) => (prev === accId ? null : accId))
              }
            />
          </div>
        </div>
      </div>

      <ExportModal
        ringId={ring.ring_id}
        isOpen={exportOpen}
        onClose={() => setExportOpen(false)}
      />

      {/* Mobile Bottom Dock */}
      <div className="overlay-panel fixed inset-x-0 bottom-0 z-40 border-t border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-2.5 md:hidden">
        <div className="flex items-center gap-2">
          <select
            aria-label="Single-bank visibility lens"
            value={siloBank ?? ''}
            onChange={(e) => onSelectSiloBank(e.target.value || null)}
            className="h-9 min-w-0 flex-1 rounded-md border border-[var(--border-ui)] bg-[var(--bg-surface)] px-2.5 text-xs text-[var(--text-primary)]"
          >
            <option value="">All banks (Unified)</option>
            {ring.all_banks.map((b) => (
              <option key={b} value={b}>
                {b.replace('BANK_', 'Bank ')} only
              </option>
            ))}
          </select>

          <button
            type="button"
            onClick={() => setTsgMode((m) => (m === '2d' ? '3d' : '2d'))}
            className="btn-secondary h-9 shrink-0 px-3 text-xs"
          >
            {tsgMode === '2d' ? (
              <>
                <Box className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                <span>3D</span>
              </>
            ) : (
              <>
                <Layers className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                <span>2D</span>
              </>
            )}
          </button>

          <button
            type="button"
            onClick={() => setExportOpen(true)}
            className="btn-primary h-9 shrink-0 px-3 text-xs"
          >
            <FileOutput className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
            <span>SAR</span>
          </button>
        </div>
      </div>
    </main>
  );
}
