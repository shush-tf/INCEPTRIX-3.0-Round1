import { useEffect, useMemo, useState } from 'react';
import {
  AlertCircle,
  AlertTriangle,
  ArrowDown,
  ArrowUp,
  ChevronLeft,
  ChevronRight,
  Clock,
  GitBranch,
  IndianRupee,
  RefreshCw,
  Repeat2,
  Search,
  ShieldAlert,
  ShieldCheck,
} from 'lucide-react';
import type { AlertItem } from '../types';
import {
  formatCompactINR,
  formatDwell,
  formatINR,
  formatPercent,
  formatTypologyLabel,
  getBankAccent,
  getRiskTone,
} from '../lib/format';
import { ActionBandBadge } from './ActionBandBadge';
import { TriageAnalytics } from './TriageAnalytics';

type SortField = 'priority_score' | 'disputed_flow_inr' | 'median_dwell_time_sec' | 'max_taint_share' | 'risk_score';

const PAGE_SIZE = 50;

export interface TriageQueueProps {
  alerts: AlertItem[];
  loading: boolean;
  error: string | null;
  onSelectRing: (ringId: string) => void;
  onRefresh: () => void;
}

function TaintProgressBar({ share }: { share: number }) {
  const clamped = Math.min(1, Math.max(0, share));
  const pct = Math.round(clamped * 100);
  const tone = getRiskTone(clamped);
  const barColor =
    tone === 'critical'
      ? 'var(--danger-bar)'
      : tone === 'warning'
        ? 'var(--warning-bar)'
        : 'var(--success-bar)';

  return (
    <div className="flex items-center gap-2.5">
      <div
        className="h-1.5 w-20 shrink-0 overflow-hidden rounded-full bg-[var(--bg-active)]"
        role="progressbar"
        aria-valuenow={pct}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-label={`Maximum taint share ${pct} percent`}
      >
        <div
          className="h-full rounded-full transition-all duration-300"
          style={{ width: `${pct}%`, backgroundColor: barColor }}
        />
      </div>
      <span className="font-mono-num text-sm font-medium text-[var(--text-primary)]">
        {formatPercent(clamped, 1)}
      </span>
    </div>
  );
}

function RiskScoreIndicator({ score }: { score: number }) {
  const tone = getRiskTone(score);
  const Icon =
    tone === 'critical'
      ? ShieldAlert
      : tone === 'warning'
        ? AlertCircle
        : ShieldCheck;

  const badgeStyle =
    tone === 'critical'
      ? {
          color: 'var(--danger)',
          backgroundColor: 'var(--danger-bg)',
          borderColor: 'var(--danger-border)',
        }
      : tone === 'warning'
        ? {
            color: 'var(--warning)',
            backgroundColor: 'var(--warning-bg)',
            borderColor: 'var(--warning-border)',
          }
        : {
            color: 'var(--success)',
            backgroundColor: 'var(--success-bg)',
            borderColor: 'var(--success-border)',
          };

  const label = tone === 'critical' ? 'High' : tone === 'warning' ? 'Medium' : 'Low';

  return (
    <span
      className="inline-flex items-center gap-1.5 rounded-md border px-2 py-0.5 text-xs font-medium"
      style={badgeStyle}
    >
      <Icon className="h-3.5 w-3.5 shrink-0" strokeWidth={1.75} aria-hidden="true" />
      <span className="font-mono-num font-semibold">{score.toFixed(2)}</span>
      <span className="sr-only">{label} risk</span>
    </span>
  );
}

function BankOverflowRow({ banks }: { banks: string[] }) {
  const visible = banks.slice(0, 2);
  const overflow = banks.length - visible.length;

  return (
    <div className="flex flex-nowrap items-center gap-1.5 overflow-hidden">
      {visible.map((bank) => (
        <span
          key={bank}
          className="inline-flex items-center gap-1.5 whitespace-nowrap rounded border border-[var(--border-subtle)] bg-[var(--bg-subtle)] px-1.5 py-0.5 text-xs font-medium text-[var(--text-secondary)]"
        >
          <span
            className="h-1.5 w-1.5 shrink-0 rounded-full"
            style={{ backgroundColor: getBankAccent(bank) }}
            aria-hidden="true"
          />
          {bank.replace('BANK_', 'Bank ')}
        </span>
      ))}
      {overflow > 0 && (
        <span
          className="inline-flex items-center whitespace-nowrap rounded border border-[var(--border-subtle)] bg-[var(--bg-subtle)] px-1.5 py-0.5 text-xs font-medium text-[var(--text-secondary)]"
          title={banks.slice(2).join(', ')}
        >
          +{overflow}
        </span>
      )}
    </div>
  );
}

export function TriageQueue({
  alerts,
  loading,
  error,
  onSelectRing,
  onRefresh,
}: TriageQueueProps) {
  const [searchQuery, setSearchQuery] = useState('');
  const [selectedTypology, setSelectedTypology] = useState<string>('ALL');
  const [cyclesOnly, setCyclesOnly] = useState(false);
  const [sortField, setSortField] = useState<SortField>('priority_score');
  const [sortDir, setSortDir] = useState<'desc' | 'asc'>('desc');
  const [page, setPage] = useState(1);

  // Reset pagination whenever filters or sort change
  useEffect(() => {
    setPage(1);
  }, [searchQuery, selectedTypology, cyclesOnly, sortField, sortDir]);

  // Dynamic typology filter chips derived straight from loaded dataset
  const typologyCounts = useMemo(() => {
    const counts = new Map<string, number>();
    for (const a of alerts) {
      const t = a.typology || 'UNKNOWN';
      counts.set(t, (counts.get(t) ?? 0) + 1);
    }
    return Array.from(counts.entries())
      .sort((a, b) => b[1] - a[1])
      .map(([typology, count]) => ({ typology, count }));
  }, [alerts]);

  const kpis = useMemo(() => {
    const totalDisputed = alerts.reduce((sum, a) => sum + a.disputed_flow_inr, 0);
    const dwells = alerts
      .map((a) => a.median_dwell_time_sec)
      .filter((d) => d > 0)
      .sort((a, b) => a - b);
    const medianDwell =
      dwells.length === 0
        ? 0
        : dwells.length % 2 === 1
          ? dwells[Math.floor(dwells.length / 2)]
          : (dwells[dwells.length / 2 - 1] + dwells[dwells.length / 2]) / 2;
    const maxRisk = alerts.reduce((mx, a) => Math.max(mx, a.risk_score), 0);
    const highRiskRings = alerts.filter((a) => a.risk_score >= 0.85).length;
    const cycleRings = alerts.filter((a) => a.cycle_count > 0).length;
    return { totalDisputed, candidateRings: alerts.length, highRiskRings, medianDwell, maxRisk, cycleRings };
  }, [alerts]);

  const handleSort = (field: SortField) => {
    if (sortField === field) {
      setSortDir((d) => (d === 'desc' ? 'asc' : 'desc'));
    } else {
      setSortField(field);
      setSortDir(field === 'median_dwell_time_sec' ? 'asc' : 'desc');
    }
  };

  const filteredAndSorted = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    const list = alerts.filter((item) => {
      if (selectedTypology !== 'ALL' && item.typology !== selectedTypology) {
        return false;
      }
      if (cyclesOnly && item.cycle_count === 0) {
        return false;
      }
      if (!q) return true;
      return (
        item.ring_id.toLowerCase().includes(q) ||
        item.typology.toLowerCase().includes(q) ||
        item.banks.some((b) => b.toLowerCase().includes(q)) ||
        String(item.community_id).includes(q)
      );
    });

    return [...list].sort((a, b) => {
      const diff = a[sortField] - b[sortField];
      return sortDir === 'desc' ? -diff : diff;
    });
  }, [alerts, searchQuery, selectedTypology, cyclesOnly, sortField, sortDir]);

  const totalPages = Math.max(1, Math.ceil(filteredAndSorted.length / PAGE_SIZE));
  const safePage = Math.min(page, totalPages);
  const pageStart = (safePage - 1) * PAGE_SIZE;
  const pageRows = filteredAndSorted.slice(pageStart, pageStart + PAGE_SIZE);

  const renderSortIcon = (field: SortField) => {
    if (sortField !== field) return null;
    return sortDir === 'desc' ? (
      <ArrowDown className="h-3.5 w-3.5 shrink-0" strokeWidth={2} aria-hidden="true" />
    ) : (
      <ArrowUp className="h-3.5 w-3.5 shrink-0" strokeWidth={2} aria-hidden="true" />
    );
  };

  return (
    <main className="mx-auto max-w-[1440px] px-4 py-6 sm:px-6 sm:py-8">
      {/* Clean Page Header */}
      <div className="mb-6 flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-[var(--text-primary)]">
            Alert Triage Queue
          </h1>
          <p className="mt-1 text-sm text-[var(--text-secondary)]">
            Cross-bank mule rings ranked by expected exposure (risk score × disputed flow). Select a case to inspect its bank swimlane graph and lineage.
          </p>
        </div>

        <button
          type="button"
          onClick={onRefresh}
          disabled={loading}
          className="btn-secondary h-9 shrink-0 px-3"
          aria-label="Refresh alert queue"
        >
          <RefreshCw
            className={`h-4 w-4 ${loading ? 'animate-spin' : ''}`}
            strokeWidth={1.75}
            aria-hidden="true"
          />
          <span>Refresh</span>
        </button>
      </div>

      {/* Compact Balanced 4-Card KPI Row */}
      <section
        aria-label="Summary metrics"
        className="mb-4 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4"
      >
        <div className="card-surface flex flex-col justify-between p-4">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-[var(--text-secondary)]">
              Total disputed flow
            </span>
            <IndianRupee className="h-4 w-4 text-[var(--text-muted)]" strokeWidth={1.75} aria-hidden="true" />
          </div>
          <div className="font-mono-num mt-2 text-2xl font-semibold tracking-tight text-[var(--text-primary)]">
            {formatINR(kpis.totalDisputed)}
          </div>
          <div className="mt-1 text-xs text-[var(--text-muted)]">
            {formatCompactINR(kpis.totalDisputed)} across queued rings
          </div>
        </div>

        <div className="card-surface flex flex-col justify-between p-4">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-[var(--text-secondary)]">
              Candidate rings scanned
            </span>
            <GitBranch className="h-4 w-4 text-[var(--text-muted)]" strokeWidth={1.75} aria-hidden="true" />
          </div>
          <div className="font-mono-num mt-2 text-2xl font-semibold tracking-tight text-[var(--text-primary)]">
            {kpis.candidateRings.toLocaleString('en-IN')}
          </div>
          <div className="mt-1 text-xs text-[var(--text-muted)]">
            <span className="font-mono-num font-medium text-[var(--text-secondary)]">
              {kpis.highRiskRings.toLocaleString('en-IN')}
            </span>{' '}
            high-risk (≥ 0.85) ·{' '}
            <span className="font-mono-num font-medium text-[var(--text-secondary)]">
              {kpis.cycleRings.toLocaleString('en-IN')}
            </span>{' '}
            with cycles
          </div>
        </div>

        <div className="card-surface flex flex-col justify-between p-4">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-[var(--text-secondary)]">
              Median dwell time
            </span>
            <Clock className="h-4 w-4 text-[var(--text-muted)]" strokeWidth={1.75} aria-hidden="true" />
          </div>
          <div className="font-mono-num mt-2 text-2xl font-semibold tracking-tight text-[var(--text-primary)]">
            {formatDwell(kpis.medianDwell)}
          </div>
          <div className="mt-1 text-xs text-[var(--text-muted)]">
            Pass-through interval between hops
          </div>
        </div>

        <div className="card-surface flex flex-col justify-between p-4">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-[var(--text-secondary)]">
              Peak ring risk score
            </span>
            <ShieldAlert className="h-4 w-4 text-[var(--text-muted)]" strokeWidth={1.75} aria-hidden="true" />
          </div>
          <div className="font-mono-num mt-2 text-2xl font-semibold tracking-tight text-[var(--danger)]">
            {kpis.maxRisk.toFixed(2)}
          </div>
          <div className="mt-1 text-xs text-[var(--text-muted)]">
            Highest combined network score
          </div>
        </div>
      </section>

      {/* Queue Overview Charts (Typology Count, Disputed Exposure, Risk Distribution) */}
      <TriageAnalytics
        alerts={alerts}
        selectedTypology={selectedTypology}
        onSelectTypology={setSelectedTypology}
      />

      {/* Error State */}
      {error && (
        <div
          role="alert"
          className="mb-5 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-[var(--danger-border)] bg-[var(--danger-bg)] px-4 py-3 text-sm text-[var(--danger)]"
        >
          <div className="flex items-center gap-2">
            <AlertTriangle className="h-4 w-4 shrink-0" strokeWidth={1.75} aria-hidden="true" />
            <span>Could not load alerts: {error}</span>
          </div>
          <button type="button" onClick={onRefresh} className="btn-secondary h-8 px-3 text-xs">
            Retry
          </button>
        </div>
      )}

      {/* Main Queue Card: Toolbar + Table */}
      <section className="card-surface overflow-hidden" aria-label="Ranked alerts table">
        <div className="flex flex-col gap-3 border-b border-[var(--border-subtle)] p-4">
          <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
            <div className="relative w-full lg:max-w-xs">
              <Search
                className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-[var(--text-muted)]"
                strokeWidth={1.75}
                aria-hidden="true"
              />
              <input
                type="search"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Filter by ring ID, bank, or cluster..."
                aria-label="Filter alerts by ring ID, bank, or cluster"
                className="h-9 w-full rounded-md border border-[var(--border-ui)] bg-[var(--bg-surface)] pl-9 pr-3 text-sm text-[var(--text-primary)] placeholder:text-[var(--text-muted)] hover:border-[var(--border-strong)]"
              />
            </div>

            <button
              type="button"
              aria-pressed={cyclesOnly}
              onClick={() => setCyclesOnly((v) => !v)}
              className={`pill-toggle self-start lg:self-auto ${
                cyclesOnly ? 'pill-toggle-active' : ''
              }`}
            >
              <Repeat2 className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
              <span>Cycles only</span>
              <span className="font-mono-num rounded bg-[var(--bg-subtle)] px-1.5 py-0.5 text-xs text-[var(--text-secondary)]">
                {kpis.cycleRings}
              </span>
            </button>
          </div>

          {/* Dynamic Typology Chips with Live Counts */}
          <div
            className="flex flex-wrap items-center gap-1.5"
            role="group"
            aria-label="Filter by typology"
          >
            <button
              type="button"
              aria-pressed={selectedTypology === 'ALL'}
              onClick={() => setSelectedTypology('ALL')}
              className={`pill-toggle ${selectedTypology === 'ALL' ? 'pill-toggle-active' : ''}`}
            >
              <span>All</span>
              <span className="font-mono-num">({alerts.length.toLocaleString('en-IN')})</span>
            </button>
            {typologyCounts.map(({ typology, count }) => {
              const active = selectedTypology === typology;
              return (
                <button
                  key={typology}
                  type="button"
                  aria-pressed={active}
                  onClick={() => setSelectedTypology(typology)}
                  className={`pill-toggle ${active ? 'pill-toggle-active' : ''}`}
                >
                  <span>{formatTypologyLabel(typology)}</span>
                  <span className="font-mono-num">({count.toLocaleString('en-IN')})</span>
                </button>
              );
            })}
          </div>
        </div>

        {/* Desktop Data Table */}
        <div className="hidden overflow-x-auto md:block">
          <table className="w-full border-collapse text-left">
            <thead>
              <tr className="border-b border-[var(--border-subtle)] bg-[var(--bg-subtle)] text-xs font-medium text-[var(--text-secondary)]">
                <th scope="col" className="px-4 py-2.5">Ring ID</th>
                <th scope="col" className="px-4 py-2.5">Typology</th>
                <th scope="col" className="px-4 py-2.5">Banks &amp; Accounts</th>
                <th scope="col" className="px-4 py-2.5">Recommended Action</th>
                <th scope="col" className="px-4 py-2.5 text-right">
                  <button
                    type="button"
                    onClick={() => handleSort('disputed_flow_inr')}
                    className="inline-flex items-center justify-end gap-1 rounded px-1 py-0.5 font-medium text-[var(--text-secondary)] hover:bg-[var(--bg-active)] hover:text-[var(--text-primary)]"
                    aria-label="Sort by disputed amount"
                  >
                    <span>Disputed ₹</span>
                    {renderSortIcon('disputed_flow_inr')}
                  </button>
                </th>
                <th scope="col" className="px-4 py-2.5 text-right">
                  <button
                    type="button"
                    onClick={() => handleSort('median_dwell_time_sec')}
                    className="inline-flex items-center justify-end gap-1 rounded px-1 py-0.5 font-medium text-[var(--text-secondary)] hover:bg-[var(--bg-active)] hover:text-[var(--text-primary)]"
                    aria-label="Sort by median dwell time"
                  >
                    <span>Median Dwell</span>
                    {renderSortIcon('median_dwell_time_sec')}
                  </button>
                </th>
                <th scope="col" className="px-4 py-2.5">
                  <button
                    type="button"
                    onClick={() => handleSort('max_taint_share')}
                    className="inline-flex items-center gap-1 rounded px-1 py-0.5 font-medium text-[var(--text-secondary)] hover:bg-[var(--bg-active)] hover:text-[var(--text-primary)]"
                    aria-label="Sort by maximum taint share"
                  >
                    <span>Max Taint</span>
                    {renderSortIcon('max_taint_share')}
                  </button>
                </th>
                <th scope="col" className="px-4 py-2.5 text-right">
                  <button
                    type="button"
                    onClick={() => handleSort('risk_score')}
                    className="inline-flex items-center justify-end gap-1 rounded px-1 py-0.5 font-medium text-[var(--text-secondary)] hover:bg-[var(--bg-active)] hover:text-[var(--text-primary)]"
                    aria-label="Sort by risk score"
                  >
                    <span>Risk Score</span>
                    {renderSortIcon('risk_score')}
                  </button>
                </th>
                <th scope="col" className="px-4 py-2.5 text-right">
                  <span className="sr-only">Action</span>
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--border-subtle)] text-sm">
              {loading && alerts.length === 0 ? (
                <tr>
                  <td colSpan={9} className="px-4 py-12 text-center text-sm text-[var(--text-muted)]">
                    Loading alert queue...
                  </td>
                </tr>
              ) : pageRows.length === 0 ? (
                <tr>
                  <td colSpan={9} className="px-4 py-12 text-center text-sm text-[var(--text-muted)]">
                    No alerts match the current search or filter criteria.
                  </td>
                </tr>
              ) : (
                pageRows.map((item) => (
                  <tr
                    key={item.ring_id}
                    onClick={() => onSelectRing(item.ring_id)}
                    className="group cursor-pointer transition-colors hover:bg-[var(--bg-hover)]"
                  >
                    <td className="whitespace-nowrap px-4 py-3">
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          onSelectRing(item.ring_id);
                        }}
                        className="rounded text-left transition-colors hover:text-[var(--accent)]"
                        aria-label={`Open investigation for ${item.ring_id}`}
                      >
                        <div className="font-mono-num text-sm font-semibold text-[var(--text-primary)] group-hover:text-[var(--accent)]">
                          {item.ring_id}
                        </div>
                        <div className="text-xs text-[var(--text-muted)]">
                          Cluster <span className="font-mono-num">{item.community_id}</span>
                        </div>
                      </button>
                    </td>

                    <td className="whitespace-nowrap px-4 py-3">
                      <div className="flex items-center gap-1.5">
                        {item.typology === 'CYCLE' ? (
                          <span
                            className="inline-flex items-center gap-1 rounded border border-[var(--danger-border)] bg-[var(--danger-bg)] px-2 py-0.5 text-xs font-semibold text-[var(--danger)]"
                            title={
                              item.cycle_count > 0
                                ? `${item.cycle_count} verified round-trip cycle(s)`
                                : 'Round-trip cycle typology'
                            }
                          >
                            <Repeat2 className="h-3 w-3 shrink-0" strokeWidth={2} aria-hidden="true" />
                            <span>{formatTypologyLabel(item.typology)}</span>
                          </span>
                        ) : (
                          <>
                            <span className="inline-flex items-center rounded border border-[var(--border-subtle)] bg-[var(--bg-subtle)] px-2 py-0.5 text-xs font-medium text-[var(--text-primary)]">
                              {formatTypologyLabel(item.typology)}
                            </span>
                            {item.cycle_count > 0 && (
                              <span
                                className="inline-flex items-center gap-1 rounded border border-[var(--danger-border)] bg-[var(--danger-bg)] px-1.5 py-0.5 text-xs font-semibold text-[var(--danger)]"
                                title={`${item.cycle_count} verified round-trip cycle(s)`}
                              >
                                <Repeat2 className="h-3 w-3 shrink-0" strokeWidth={2} aria-hidden="true" />
                                <span>Cycle</span>
                              </span>
                            )}
                          </>
                        )}
                      </div>
                    </td>

                    <td className="px-4 py-3">
                      <div className="flex flex-col gap-1">
                        <BankOverflowRow banks={item.banks} />
                        <span className="text-xs text-[var(--text-muted)]">
                          <span className="font-mono-num">{item.account_count}</span> accounts ·{' '}
                          <span className="font-mono-num">{item.banks.length}</span> banks
                        </span>
                      </div>
                    </td>

                    <td className="whitespace-nowrap px-4 py-3">
                      <ActionBandBadge band={item.action_band} />
                    </td>

                    <td className="whitespace-nowrap px-4 py-3 text-right">
                      <div className="font-mono-num text-sm font-medium text-[var(--text-primary)]">
                        {formatINR(item.disputed_flow_inr)}
                      </div>
                    </td>

                    <td className="whitespace-nowrap px-4 py-3 text-right">
                      <span className="font-mono-num text-sm text-[var(--text-secondary)]">
                        {formatDwell(item.median_dwell_time_sec)}
                      </span>
                    </td>

                    <td className="whitespace-nowrap px-4 py-3">
                      <TaintProgressBar share={item.max_taint_share} />
                    </td>

                    <td className="whitespace-nowrap px-4 py-3 text-right">
                      <RiskScoreIndicator score={item.risk_score} />
                    </td>

                    <td className="whitespace-nowrap px-4 py-3 text-right">
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          onSelectRing(item.ring_id);
                        }}
                        className="btn-secondary h-8 whitespace-nowrap px-2.5 text-xs font-medium group-hover:border-[var(--accent)] group-hover:bg-[var(--accent-soft)] group-hover:text-[var(--accent)]"
                        aria-label={`Inspect Graph for ${item.ring_id}`}
                      >
                        <span>Inspect Graph →</span>
                      </button>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>

        {/* Mobile Card Stack (< 768px) */}
        <div className="divide-y divide-[var(--border-subtle)] md:hidden">
          {pageRows.map((item) => (
            <button
              key={item.ring_id}
              type="button"
              onClick={() => onSelectRing(item.ring_id)}
              className="block w-full p-4 text-left transition-colors hover:bg-[var(--bg-hover)]"
            >
              <div className="flex items-start justify-between gap-2">
                <div>
                  <div className="flex items-center gap-2">
                    <span className="font-mono-num text-sm font-semibold text-[var(--text-primary)]">
                      {item.ring_id}
                    </span>
                    <span className="text-xs font-medium text-[var(--text-secondary)]">
                      {formatTypologyLabel(item.typology)}
                    </span>
                  </div>
                  <div className="mt-1.5">
                    <ActionBandBadge band={item.action_band} />
                  </div>
                </div>
                <RiskScoreIndicator score={item.risk_score} />
              </div>

              <div className="mt-3 grid grid-cols-2 gap-3 text-sm">
                <div>
                  <div className="text-xs text-[var(--text-muted)]">Disputed flow</div>
                  <div className="font-mono-num font-medium text-[var(--text-primary)]">
                    {formatINR(item.disputed_flow_inr)}
                  </div>
                </div>
                <div>
                  <div className="text-xs text-[var(--text-muted)]">Median dwell</div>
                  <div className="font-mono-num font-medium text-[var(--text-primary)]">
                    {formatDwell(item.median_dwell_time_sec)}
                  </div>
                </div>
                <div className="col-span-2">
                  <div className="mb-1 text-xs text-[var(--text-muted)]">
                    Max taint share · <span className="font-mono-num">{item.account_count}</span> accounts across <span className="font-mono-num">{item.banks.length}</span> banks
                  </div>
                  <TaintProgressBar share={item.max_taint_share} />
                </div>
              </div>

              <div className="mt-3 flex justify-end border-t border-[var(--border-subtle)] pt-2.5">
                <span className="inline-flex items-center rounded-md border border-[var(--accent-border)] bg-[var(--accent-soft)] px-2.5 py-1 text-xs font-medium text-[var(--accent)]">
                  Inspect Graph →
                </span>
              </div>
            </button>
          ))}
        </div>

        {/* Footer with Pagination (scales effortlessly to 2,484+ rings) */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[var(--border-subtle)] bg-[var(--bg-subtle)] px-4 py-2.5 text-xs text-[var(--text-muted)]">
          <span>
            Showing{' '}
            <span className="font-mono-num font-medium text-[var(--text-secondary)]">
              {filteredAndSorted.length === 0 ? 0 : pageStart + 1}–{Math.min(pageStart + PAGE_SIZE, filteredAndSorted.length)}
            </span>{' '}
            of{' '}
            <span className="font-mono-num font-medium text-[var(--text-secondary)]">
              {filteredAndSorted.length.toLocaleString('en-IN')}
            </span>{' '}
            matching rings
          </span>

          {totalPages > 1 ? (
            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={safePage <= 1}
                onClick={() => setPage((p) => Math.max(1, p - 1))}
                className="btn-secondary h-7 px-2 text-xs"
                aria-label="Previous page"
              >
                <ChevronLeft className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                <span>Prev</span>
              </button>
              <span className="font-mono-num text-[var(--text-secondary)]">
                Page {safePage} / {totalPages}
              </span>
              <button
                type="button"
                disabled={safePage >= totalPages}
                onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                className="btn-secondary h-7 px-2 text-xs"
                aria-label="Next page"
              >
                <span>Next</span>
                <ChevronRight className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
              </button>
            </div>
          ) : (
            <span>
              Sorted by <span className="font-medium text-[var(--text-secondary)]">{sortField.replace(/_/g, ' ')}</span> ({sortDir === 'desc' ? 'high to low' : 'low to high'})
            </span>
          )}
        </div>
      </section>
    </main>
  );
}
