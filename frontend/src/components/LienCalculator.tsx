import { useMemo, useState } from 'react';
import { Scale, ShieldCheck } from 'lucide-react';
import type { EnrichedAccount } from '../types';
import {
  formatINR,
  formatPercent,
  formatRoleLabel,
  getBankAccent,
} from '../lib/format';
import { ActionBandBadge } from './ActionBandBadge';

export interface LienCalculatorProps {
  accounts: EnrichedAccount[];
  selectedAccountId: string | null;
  onSelectAccount: (accountId: string) => void;
}

type LienBasis = 'haircut' | 'fifo';

export function LienCalculator({
  accounts,
  selectedAccountId,
  onSelectAccount,
}: LienCalculatorProps) {
  const [basis, setBasis] = useState<LienBasis>('haircut');

  const totals = useMemo(() => {
    const totalBalance = accounts.reduce((s, a) => s + a.account_balance_inr, 0);
    const totalHaircut = accounts.reduce(
      (s, a) => s + Math.min(a.account_balance_inr, a.haircut_tainted_inr),
      0,
    );
    const totalFifo = accounts.reduce(
      (s, a) => s + Math.min(a.account_balance_inr, a.fifo_tainted_inr),
      0,
    );
    const activeRecoverable = basis === 'haircut' ? totalHaircut : totalFifo;
    const cleanProtected = Math.max(0, totalBalance - activeRecoverable);
    return {
      totalBalance,
      totalHaircut,
      totalFifo,
      activeRecoverable,
      cleanProtected,
    };
  }, [accounts, basis]);

  return (
    <section className="card-surface flex h-full flex-col overflow-hidden" aria-labelledby="lien-heading">
      <div className="flex flex-col justify-between gap-3 border-b border-[var(--border-subtle)] px-4 py-4 sm:flex-row sm:items-center sm:px-5">
        <div>
          <h2 id="lien-heading" className="text-base font-semibold text-[var(--text-primary)]">
            Targeted Lien Calculator
          </h2>
          <p className="mt-0.5 text-xs text-[var(--text-muted)]">
            Compare proportional Haircut and chronological FIFO taint against clean balances.
          </p>
        </div>

        <div
          className="inline-flex items-center gap-1 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-subtle)] p-0.5"
          role="group"
          aria-label="Select lien calculation basis"
        >
          <button
            type="button"
            aria-pressed={basis === 'haircut'}
            onClick={() => setBasis('haircut')}
            className={`rounded px-2.5 py-1 text-xs font-medium transition-colors ${
              basis === 'haircut'
                ? 'bg-[var(--bg-surface)] text-[var(--text-primary)] shadow-sm'
                : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
            }`}
          >
            Haircut
          </button>
          <button
            type="button"
            aria-pressed={basis === 'fifo'}
            onClick={() => setBasis('fifo')}
            className={`rounded px-2.5 py-1 text-xs font-medium transition-colors ${
              basis === 'fifo'
                ? 'bg-[var(--bg-surface)] text-[var(--text-primary)] shadow-sm'
                : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
            }`}
          >
            FIFO
          </button>
        </div>
      </div>

      {/* Summary KPI Mini-Row */}
      <div className="grid grid-cols-1 gap-3 border-b border-[var(--border-subtle)] p-4 sm:grid-cols-3 sm:px-5">
        <div className="well-surface p-3">
          <div className="flex items-center justify-between text-xs font-medium text-[var(--text-secondary)]">
            <span>Recoverable ({basis === 'haircut' ? 'Haircut' : 'FIFO'})</span>
            <Scale className="h-3.5 w-3.5 text-[var(--text-muted)]" strokeWidth={1.75} aria-hidden="true" />
          </div>
          <div className="font-mono-num mt-1 text-lg font-semibold text-[var(--danger)]">
            {formatINR(totals.activeRecoverable)}
          </div>
          <div className="mt-0.5 text-xs text-[var(--text-muted)]">
            vs {basis === 'haircut' ? 'FIFO' : 'Haircut'}{' '}
            <span className="font-mono-num">
              {formatINR(basis === 'haircut' ? totals.totalFifo : totals.totalHaircut)}
            </span>
          </div>
        </div>

        <div className="well-surface p-3">
          <div className="flex items-center justify-between text-xs font-medium text-[var(--text-secondary)]">
            <span>Protected clean funds</span>
            <ShieldCheck className="h-3.5 w-3.5 text-[var(--text-muted)]" strokeWidth={1.75} aria-hidden="true" />
          </div>
          <div className="font-mono-num mt-1 text-lg font-semibold text-[var(--success)]">
            {formatINR(totals.cleanProtected)}
          </div>
          <div className="mt-0.5 text-xs text-[var(--text-muted)]">
            Excluded from blanket freeze
          </div>
        </div>

        <div className="well-surface p-3">
          <div className="text-xs font-medium text-[var(--text-secondary)]">
            Total ledger balance
          </div>
          <div className="font-mono-num mt-1 text-lg font-semibold text-[var(--text-primary)]">
            {formatINR(totals.totalBalance)}
          </div>
          <div className="mt-0.5 text-xs text-[var(--text-muted)]">
            {totals.totalBalance > 0
              ? `${formatPercent(totals.cleanProtected / totals.totalBalance, 1)} clean retained`
              : 'No balance recorded'}
          </div>
        </div>
      </div>

      {/* Per-account Comparison Table */}
      <div className="flex-1 overflow-x-auto">
        <table className="w-full min-w-[680px] border-collapse text-left">
          <thead>
            <tr className="border-b border-[var(--border-subtle)] bg-[var(--bg-subtle)] text-xs font-medium text-[var(--text-secondary)]">
              <th scope="col" className="px-4 py-2.5">Account</th>
              <th scope="col" className="px-3 py-2.5 text-right">Balance</th>
              <th scope="col" className="px-3 py-2.5 text-right">Haircut</th>
              <th scope="col" className="px-3 py-2.5 text-right">FIFO</th>
              <th scope="col" className="px-3 py-2.5 text-right">Clean Funds</th>
              <th scope="col" className="w-28 px-3 py-2.5">Split</th>
              <th scope="col" className="px-4 py-2.5 text-right">Action Band</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-[var(--border-subtle)] text-sm">
            {accounts.map((acc) => {
              const activeTaint =
                basis === 'haircut'
                  ? Math.min(acc.account_balance_inr, acc.haircut_tainted_inr)
                  : Math.min(acc.account_balance_inr, acc.fifo_tainted_inr);
              const cleanLeft = Math.max(0, acc.account_balance_inr - activeTaint);
              const taintedPct =
                acc.account_balance_inr > 0
                  ? Math.min(100, (activeTaint / acc.account_balance_inr) * 100)
                  : 0;
              const isSelected = selectedAccountId === acc.account_id;

              return (
                <tr
                  key={acc.account_id}
                  onClick={() => onSelectAccount(acc.account_id)}
                  className="cursor-pointer transition-colors hover:bg-[var(--bg-hover)]"
                  style={{ backgroundColor: isSelected ? 'var(--accent-soft)' : undefined }}
                >
                  <td className="px-4 py-3">
                    <div className="flex items-center gap-1.5">
                      <span
                        className="h-2 w-2 shrink-0 rounded-full"
                        style={{ backgroundColor: getBankAccent(acc.bank_id) }}
                        aria-hidden="true"
                      />
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          onSelectAccount(acc.account_id);
                        }}
                        className="font-mono-num text-sm font-semibold text-[var(--text-primary)] hover:text-[var(--accent)]"
                      >
                        {acc.account_id}
                      </button>
                      {acc.is_external_stub && (
                        <span className="rounded border border-[var(--danger-border)] bg-[var(--danger-bg)] px-1.5 py-0.5 text-xs font-medium text-[var(--danger)]">
                          Stub
                        </span>
                      )}
                    </div>
                    <div className="pl-3.5 text-xs text-[var(--text-muted)]">
                      {acc.bank_id.replace('BANK_', 'Bank ')} · {formatRoleLabel(acc.role_hint)}
                    </div>
                  </td>

                  <td className="whitespace-nowrap px-3 py-3 text-right font-mono-num text-sm text-[var(--text-primary)]">
                    {formatINR(acc.account_balance_inr)}
                  </td>

                  <td
                    className="whitespace-nowrap px-3 py-3 text-right font-mono-num text-sm"
                    style={{
                      fontWeight: basis === 'haircut' ? 600 : 400,
                      color: acc.haircut_tainted_inr > 0 ? 'var(--danger)' : 'var(--text-muted)',
                    }}
                  >
                    {formatINR(acc.haircut_tainted_inr)}
                  </td>

                  <td
                    className="whitespace-nowrap px-3 py-3 text-right font-mono-num text-sm"
                    style={{
                      fontWeight: basis === 'fifo' ? 600 : 400,
                      color: acc.fifo_tainted_inr > 0 ? 'var(--warning)' : 'var(--text-muted)',
                    }}
                  >
                    {formatINR(acc.fifo_tainted_inr)}
                  </td>

                  <td className="whitespace-nowrap px-3 py-3 text-right font-mono-num text-sm font-medium text-[var(--success)]">
                    {formatINR(cleanLeft)}
                  </td>

                  <td className="px-3 py-3">
                    <div
                      className="flex h-1.5 w-full overflow-hidden rounded-full bg-[var(--bg-active)]"
                      aria-label={`${Math.round(taintedPct)}% tainted, ${Math.round(100 - taintedPct)}% clean`}
                    >
                      <div
                        className="h-full"
                        style={{
                          width: `${taintedPct}%`,
                          backgroundColor: basis === 'haircut' ? 'var(--danger-bar)' : 'var(--warning-bar)',
                        }}
                      />
                      <div
                        className="h-full"
                        style={{
                          width: `${Math.max(0, 100 - taintedPct)}%`,
                          backgroundColor: 'var(--success-bar)',
                        }}
                      />
                    </div>
                  </td>

                  <td className="whitespace-nowrap px-4 py-3 text-right">
                    <ActionBandBadge band={acc.action_band} />
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}
