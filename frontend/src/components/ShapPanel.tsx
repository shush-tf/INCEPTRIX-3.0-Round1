import { useMemo } from 'react';
import { RotateCcw } from 'lucide-react';
import type { EnrichedAccount, ShapReason } from '../types';
import { formatFeatureLabel } from '../lib/format';

export interface ShapPanelProps {
  ringId: string;
  ringRiskScore: number;
  ringShapReasons: ShapReason[];
  accounts: EnrichedAccount[];
  selectedAccountId: string | null;
  onSelectAccount: (accountId: string | null) => void;
}

export function ShapPanel({
  ringId,
  ringRiskScore,
  ringShapReasons,
  accounts,
  selectedAccountId,
  onSelectAccount,
}: ShapPanelProps) {
  const activeAccount = useMemo(
    () => accounts.find((a) => a.account_id === selectedAccountId) ?? null,
    [accounts, selectedAccountId],
  );

  const reasons = useMemo(() => {
    const raw = activeAccount ? activeAccount.top_shap_reasons : ringShapReasons;
    return [...raw].sort((a, b) => Math.abs(b.contribution) - Math.abs(a.contribution));
  }, [activeAccount, ringShapReasons]);

  const maxAbs = useMemo(
    () => Math.max(0.15, ...reasons.map((r) => Math.abs(r.contribution))),
    [reasons],
  );

  return (
    <section className="card-surface flex h-full flex-col p-4 sm:p-5" aria-labelledby="shap-heading">
      <div className="mb-4 flex flex-wrap items-start justify-between gap-2 border-b border-[var(--border-subtle)] pb-3.5">
        <div>
          <h2 id="shap-heading" className="text-base font-semibold text-[var(--text-primary)]">
            Why flagged —{' '}
            <span className="font-mono-num">
              {activeAccount ? activeAccount.account_id : ringId}
            </span>
          </h2>
          <p className="mt-0.5 text-xs text-[var(--text-muted)]">
            TreeSHAP feature attribution for {activeAccount ? 'selected account' : 'ring-level risk score'}.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <span className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-subtle)] px-2.5 py-1 text-xs font-medium text-[var(--text-primary)]">
            Score{' '}
            <span className="font-mono-num font-semibold">
              {(activeAccount ? activeAccount.risk_score : ringRiskScore).toFixed(2)}
            </span>
          </span>
          {activeAccount && (
            <button
              type="button"
              onClick={() => onSelectAccount(null)}
              className="btn-secondary h-7 px-2 text-xs"
            >
              <RotateCcw className="h-3 w-3" strokeWidth={1.75} aria-hidden="true" />
              <span>Ring</span>
            </button>
          )}
        </div>
      </div>

      {/* Account Scope Pills */}
      <div className="mb-4 flex flex-wrap items-center gap-1.5" role="group" aria-label="Select SHAP attribution scope">
        <button
          type="button"
          aria-pressed={!activeAccount}
          onClick={() => onSelectAccount(null)}
          className={`pill-toggle ${!activeAccount ? 'pill-toggle-active' : ''}`}
        >
          Ring summary
        </button>
        {accounts.map((acc) => {
          const isCurrent = selectedAccountId === acc.account_id;
          return (
            <button
              key={acc.account_id}
              type="button"
              aria-pressed={isCurrent}
              onClick={() => onSelectAccount(acc.account_id)}
              className={`pill-toggle font-mono-num ${isCurrent ? 'pill-toggle-active' : ''}`}
            >
              {acc.account_id}
              {acc.is_external_stub ? '*' : ''}
            </button>
          );
        })}
      </div>

      <div className="mb-3 flex items-center justify-between text-xs font-medium">
        <span className="text-[var(--success)]">Mitigating (−)</span>
        <span className="text-[var(--text-muted)]">Baseline</span>
        <span className="text-[var(--danger)]">Risk driver (+)</span>
      </div>

      <div className="space-y-2.5">
        {reasons.length === 0 ? (
          <div className="well-surface p-6 text-center text-sm text-[var(--text-muted)]">
            No feature attributions available for this selection.
          </div>
        ) : (
          reasons.map((item) => {
            const isPositive = item.contribution >= 0;
            const widthPct = Math.min(100, (Math.abs(item.contribution) / maxAbs) * 100);
            const barColor = !isPositive
              ? 'var(--success-bar)'
              : item.contribution >= 0.28
                ? 'var(--danger-bar)'
                : 'var(--warning-bar)';
            const textColor = !isPositive
              ? 'var(--success)'
              : item.contribution >= 0.28
                ? 'var(--danger)'
                : 'var(--warning)';

            return (
              <div
                key={item.feature}
                className="rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-3"
              >
                <div className="mb-2 flex items-baseline justify-between gap-2">
                  <div className="min-w-0">
                    <div className="text-sm font-medium text-[var(--text-primary)]">
                      {formatFeatureLabel(item.feature)}
                    </div>
                    <div className="text-xs text-[var(--text-muted)]">
                      Observed: <span className="font-mono-num text-[var(--text-secondary)]">{item.display_value}</span>
                    </div>
                  </div>
                  <span
                    className="font-mono-num shrink-0 text-sm font-semibold"
                    style={{ color: textColor }}
                  >
                    {isPositive ? '+' : ''}
                    {item.contribution.toFixed(2)}
                  </span>
                </div>

                <div className="grid grid-cols-2 items-center" aria-hidden="true">
                  <div className="flex h-2 justify-end rounded-l-full border-r border-[var(--border-strong)] bg-[var(--bg-active)] pr-px">
                    {!isPositive && (
                      <div
                        className="h-full rounded-l-full transition-all duration-300"
                        style={{ width: `${widthPct}%`, backgroundColor: barColor }}
                      />
                    )}
                  </div>
                  <div className="flex h-2 justify-start rounded-r-full bg-[var(--bg-active)] pl-px">
                    {isPositive && (
                      <div
                        className="h-full rounded-r-full transition-all duration-300"
                        style={{ width: `${widthPct}%`, backgroundColor: barColor }}
                      />
                    )}
                  </div>
                </div>
              </div>
            );
          })
        )}
      </div>
    </section>
  );
}
