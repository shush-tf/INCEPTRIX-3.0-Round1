import { useMemo } from 'react';
import { BarChart3, IndianRupee, PieChart } from 'lucide-react';
import type { AlertItem } from '../types';
import { formatINR, formatTypologyLabel } from '../lib/format';

type FlowScale = 'Cr' | 'L' | 'K' | 'INR';

function resolveFlowScale(maxFlow: number): FlowScale {
  if (maxFlow >= 1e9) return 'Cr';
  if (maxFlow >= 1e5) return 'L';
  if (maxFlow >= 1e3) return 'K';
  return 'INR';
}

function formatTypologyFlowINR(amount: number, scale: FlowScale): string {
  const safe = Number.isFinite(amount) ? amount : 0;
  const sign = safe < 0 ? '-' : '';
  const absVal = Math.abs(safe);
  if (scale === 'Cr') return `${sign}₹${(absVal / 1e7).toFixed(2)} Cr`;
  if (scale === 'L') return `${sign}₹${(absVal / 1e5).toFixed(2)} L`;
  if (scale === 'K') return `${sign}₹${(absVal / 1e3).toFixed(2)} K`;
  return formatINR(safe);
}

export interface TriageAnalyticsProps {
  alerts: AlertItem[];
  selectedTypology: string;
  onSelectTypology: (typology: string) => void;
}

const RISK_BINS = [
  { id: 'low', label: '< 0.50', min: 0, max: 0.5, color: 'var(--success-bar)', textColor: 'var(--success)', ariaLabel: 'Low risk below 0.50' },
  { id: 'mod', label: '0.50–0.69', min: 0.5, max: 0.7, color: 'var(--accent)', textColor: 'var(--accent)', ariaLabel: 'Moderate risk 0.50 to 0.69' },
  { id: 'high', label: '0.70–0.84', min: 0.7, max: 0.85, color: 'var(--warning-bar)', textColor: 'var(--warning)', ariaLabel: 'High risk 0.70 to 0.84' },
  { id: 'crit', label: '0.85+', min: 0.85, max: 1.01, color: 'var(--danger-bar)', textColor: 'var(--danger)', ariaLabel: 'Critical risk 0.85 and above' },
] as const;

export function TriageAnalytics({
  alerts,
  selectedTypology,
  onSelectTypology,
}: TriageAnalyticsProps) {
  const typologyStats = useMemo(() => {
    const map = new Map<string, { typology: string; count: number; flow: number; cycles: number }>();
    for (const a of alerts) {
      const key = a.typology || 'UNKNOWN';
      const existing = map.get(key) ?? { typology: key, count: 0, flow: 0, cycles: 0 };
      existing.count += 1;
      existing.flow += a.disputed_flow_inr;
      if (a.cycle_count > 0) existing.cycles += 1;
      map.set(key, existing);
    }
    const list = Array.from(map.values()).sort((a, b) => b.count - a.count);
    const totalCount = Math.max(1, alerts.length);
    const totalFlow = Math.max(1, alerts.reduce((s, a) => s + a.disputed_flow_inr, 0));
    const maxCount = Math.max(1, ...list.map((i) => i.count));
    const maxFlow = Math.max(1, ...list.map((i) => i.flow));
    const flowScale = resolveFlowScale(maxFlow);
    return {
      byCount: list,
      byFlow: [...list].sort((a, b) => b.flow - a.flow),
      totalCount,
      totalFlow,
      maxCount,
      maxFlow,
      flowScale,
    };
  }, [alerts]);

  const riskDistribution = useMemo(() => {
    const counts = RISK_BINS.map((bin) => ({
      ...bin,
      count: alerts.filter((a) => a.risk_score >= bin.min && a.risk_score < bin.max).length,
    }));
    const maxBin = Math.max(1, ...counts.map((c) => c.count));
    return { counts, maxBin };
  }, [alerts]);

  if (alerts.length === 0) return null;

  return (
    <section
      aria-label="Queue distribution charts"
      className="mb-6 grid grid-cols-1 gap-4 lg:grid-cols-3"
    >
      {/* Chart 1: Ring Count by Typology (Clickable Filter) */}
      <div className="card-surface flex flex-col p-4">
        <div className="mb-3 flex items-center justify-between">
          <div>
            <h2 className="text-sm font-semibold text-[var(--text-primary)]">
              Rings by typology
            </h2>
            <p className="text-xs text-[var(--text-muted)]">
              Click a bar to filter the queue
            </p>
          </div>
          <PieChart className="h-4 w-4 text-[var(--text-muted)]" strokeWidth={1.75} aria-hidden="true" />
        </div>

        <div className="space-y-2.5">
          {typologyStats.byCount.map((item) => {
            const pctWidth = Math.max(3, (item.count / typologyStats.maxCount) * 100);
            const sharePct = ((item.count / typologyStats.totalCount) * 100).toFixed(1);
            const isSelected = selectedTypology === item.typology;

            return (
              <button
                key={item.typology}
                type="button"
                aria-pressed={isSelected}
                onClick={() => onSelectTypology(isSelected ? 'ALL' : item.typology)}
                className={`block w-full rounded-md border px-2.5 py-1.5 text-left transition-colors ${
                  isSelected
                    ? 'border-[var(--accent-border)] bg-[var(--accent-soft)]'
                    : 'border-transparent hover:bg-[var(--bg-hover)]'
                }`}
              >
                <div className="mb-1 flex items-center justify-between gap-2 text-xs">
                  <span className={`truncate font-medium ${isSelected ? 'text-[var(--accent)]' : 'text-[var(--text-primary)]'}`}>
                    {formatTypologyLabel(item.typology)}
                  </span>
                  <span className="font-mono-num shrink-0 text-[var(--text-secondary)]">
                    {item.count.toLocaleString('en-IN')}{' '}
                    <span className="text-[var(--text-muted)]">({sharePct}%)</span>
                  </span>
                </div>
                <div className="h-2 w-full overflow-hidden rounded-full bg-[var(--bg-active)]">
                  <div
                    className="h-full rounded-full transition-all duration-300"
                    style={{
                      width: `${pctWidth}%`,
                      backgroundColor: item.typology === 'CYCLE' ? 'var(--danger-bar)' : 'var(--accent)',
                      opacity: selectedTypology !== 'ALL' && !isSelected ? 0.35 : 1,
                    }}
                  />
                </div>
              </button>
            );
          })}
        </div>
      </div>

      {/* Chart 2: Disputed Flow Exposure by Typology */}
      <div className="card-surface flex flex-col p-4">
        <div className="mb-3 flex items-center justify-between">
          <div>
            <h2 className="text-sm font-semibold text-[var(--text-primary)]">
              Disputed flow by typology
            </h2>
            <p className="text-xs text-[var(--text-muted)]">
              Where monetary exposure concentrates
            </p>
          </div>
          <IndianRupee className="h-4 w-4 text-[var(--text-muted)]" strokeWidth={1.75} aria-hidden="true" />
        </div>

        <div className="space-y-2.5">
          {typologyStats.byFlow.map((item) => {
            const pctWidth = Math.max(3, (item.flow / typologyStats.maxFlow) * 100);
            const sharePct = ((item.flow / typologyStats.totalFlow) * 100).toFixed(1);
            const isSelected = selectedTypology === item.typology;

            return (
              <button
                key={item.typology}
                type="button"
                aria-pressed={isSelected}
                onClick={() => onSelectTypology(isSelected ? 'ALL' : item.typology)}
                className={`block w-full rounded-md border px-2.5 py-1.5 text-left transition-colors ${
                  isSelected
                    ? 'border-[var(--accent-border)] bg-[var(--accent-soft)]'
                    : 'border-transparent hover:bg-[var(--bg-hover)]'
                }`}
                title={`${formatTypologyLabel(item.typology)}: ${formatINR(item.flow)}`}
              >
                <div className="mb-1 flex items-center justify-between gap-2 text-xs">
                  <span className={`truncate font-medium ${isSelected ? 'text-[var(--accent)]' : 'text-[var(--text-primary)]'}`}>
                    {formatTypologyLabel(item.typology)}
                  </span>
                  <span className="font-mono-num shrink-0 text-[var(--text-secondary)]">
                    {formatTypologyFlowINR(item.flow, typologyStats.flowScale)}{' '}
                    <span className="text-[var(--text-muted)]">({sharePct}%)</span>
                  </span>
                </div>
                <div className="h-2 w-full overflow-hidden rounded-full bg-[var(--bg-active)]">
                  <div
                    className="h-full rounded-full transition-all duration-300"
                    style={{
                      width: `${pctWidth}%`,
                      backgroundColor: item.typology === 'CYCLE' ? 'var(--danger-bar)' : 'var(--warning-bar)',
                      opacity: selectedTypology !== 'ALL' && !isSelected ? 0.35 : 1,
                    }}
                  />
                </div>
              </button>
            );
          })}
        </div>
      </div>

      {/* Chart 3: Risk Score Distribution Histogram */}
      <div className="card-surface flex flex-col p-4">
        <div className="mb-3 flex items-center justify-between">
          <div>
            <h2 className="text-sm font-semibold text-[var(--text-primary)]">
              Risk score distribution
            </h2>
            <p className="text-xs text-[var(--text-muted)]">
              Ring count across severity bands
            </p>
          </div>
          <BarChart3 className="h-4 w-4 text-[var(--text-muted)]" strokeWidth={1.75} aria-hidden="true" />
        </div>

        <div className="flex flex-1 flex-col justify-end pt-2">
          <div className="grid h-36 grid-cols-4 items-end gap-3 border-b border-[var(--border-subtle)] pb-1">
            {riskDistribution.counts.map((bin) => {
              const heightPct = bin.count === 0 ? 0 : Math.max(8, (bin.count / riskDistribution.maxBin) * 100);
              return (
                <div
                  key={bin.id}
                  className="flex h-full flex-col items-center justify-end gap-1.5"
                  aria-label={`${bin.ariaLabel}: ${bin.count} rings`}
                >
                  <span
                    className="font-mono-num text-xs font-semibold"
                    style={{ color: bin.count > 0 ? bin.textColor : 'var(--text-muted)' }}
                  >
                    {bin.count.toLocaleString('en-IN')}
                  </span>
                  <div className="flex w-full max-w-[52px] flex-1 items-end justify-center rounded-t bg-[var(--bg-subtle)]">
                    {bin.count > 0 && (
                      <div
                        className="w-full rounded-t transition-all duration-300"
                        style={{ height: `${heightPct}%`, backgroundColor: bin.color }}
                      />
                    )}
                  </div>
                </div>
              );
            })}
          </div>
          <div className="mt-2 grid grid-cols-4 gap-3 text-center">
            {riskDistribution.counts.map((bin) => (
              <span key={bin.id} className="font-mono-num text-xs text-[var(--text-secondary)]">
                {bin.label}
              </span>
            ))}
          </div>
        </div>
      </div>
    </section>
  );
}
