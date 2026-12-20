import { useMemo } from 'react';
import { ArrowRight } from 'lucide-react';
import type { TransactionEdge } from '../types';
import {
  formatDwell,
  formatINR,
  formatTimestampFull,
  getBankAccent,
} from '../lib/format';

export interface FundFlowTableProps {
  edges: TransactionEdge[];
  selectedEdgeId: string | null;
  selectedAccountId: string | null;
  onSelectEdge: (txId: string) => void;
}

export function FundFlowTable({
  edges,
  selectedEdgeId,
  selectedAccountId,
  onSelectEdge,
}: FundFlowTableProps) {
  const maxAmount = useMemo(
    () => Math.max(1, ...edges.map((e) => e.amount_inr)),
    [edges],
  );
  const totalAmount = useMemo(
    () => edges.reduce((sum, e) => sum + e.amount_inr, 0),
    [edges],
  );

  return (
    <section className="card-surface overflow-hidden" aria-labelledby="fundflow-heading">
      <div className="flex flex-col justify-between gap-2 border-b border-[var(--border-subtle)] px-4 py-4 sm:flex-row sm:items-center sm:px-5">
        <div>
          <h2 id="fundflow-heading" className="text-base font-semibold text-[var(--text-primary)]">
            Chronological Fund-Flow Ledger
          </h2>
          <p className="mt-0.5 text-xs text-[var(--text-muted)]">
            Ordered transfer sequence with interbank corridors and relative flow proportion.
          </p>
        </div>
        <div className="text-sm text-[var(--text-secondary)]">
          <span className="font-mono-num font-medium text-[var(--text-primary)]">{edges.length}</span> transfers ·{' '}
          <span className="font-mono-num font-semibold text-[var(--text-primary)]">
            {formatINR(totalAmount)}
          </span>
        </div>
      </div>

      <div className="overflow-x-auto">
        <table className="w-full min-w-[820px] border-collapse text-left">
          <thead>
            <tr className="border-b border-[var(--border-subtle)] bg-[var(--bg-subtle)] text-xs font-medium text-[var(--text-secondary)]">
              <th scope="col" className="px-4 py-2.5">TX ID</th>
              <th scope="col" className="px-4 py-2.5">Timestamp (UTC)</th>
              <th scope="col" className="px-4 py-2.5">Counterparties</th>
              <th scope="col" className="px-4 py-2.5">Bank Corridor</th>
              <th scope="col" className="px-4 py-2.5">Rail</th>
              <th scope="col" className="px-4 py-2.5 text-right">Amount (₹)</th>
              <th scope="col" className="px-4 py-2.5 text-right">Hop Delta</th>
              <th scope="col" className="w-40 px-4 py-2.5">Relative Share</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-[var(--border-subtle)] text-sm">
            {edges.map((edge) => {
              const sharePct = Math.round((edge.amount_inr / maxAmount) * 100);
              const isSelected = selectedEdgeId === edge.tx_id;
              const touchesSelectedAcc =
                selectedAccountId === edge.sender_id ||
                selectedAccountId === edge.receiver_id;

              return (
                <tr
                  key={edge.tx_id}
                  onClick={() => onSelectEdge(edge.tx_id)}
                  className="cursor-pointer transition-colors hover:bg-[var(--bg-hover)]"
                  style={{
                    backgroundColor: isSelected
                      ? 'var(--accent-soft)'
                      : touchesSelectedAcc
                        ? 'var(--warning-bg)'
                        : undefined,
                  }}
                >
                  <td className="whitespace-nowrap px-4 py-3 font-mono-num text-sm font-medium text-[var(--text-primary)]">
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        onSelectEdge(edge.tx_id);
                      }}
                      className="rounded hover:text-[var(--accent)]"
                    >
                      {edge.tx_id}
                    </button>
                  </td>

                  <td className="whitespace-nowrap px-4 py-3 font-mono-num text-xs text-[var(--text-secondary)]">
                    {formatTimestampFull(edge.timestamp_iso)}
                  </td>

                  <td className="whitespace-nowrap px-4 py-3 font-mono-num text-sm text-[var(--text-primary)]">
                    <span className="inline-flex items-center gap-1.5">
                      <span>{edge.sender_id}</span>
                      <ArrowRight className="h-3.5 w-3.5 text-[var(--text-muted)]" strokeWidth={1.75} aria-hidden="true" />
                      <span>{edge.receiver_id}</span>
                    </span>
                  </td>

                  <td className="whitespace-nowrap px-4 py-3">
                    <div className="flex items-center gap-1.5 text-xs text-[var(--text-secondary)]">
                      <span className="inline-flex items-center gap-1">
                        <span
                          className="h-1.5 w-1.5 rounded-full"
                          style={{ backgroundColor: getBankAccent(edge.sender_bank) }}
                          aria-hidden="true"
                        />
                        {edge.sender_bank.replace('BANK_', 'Bank ')}
                      </span>
                      <ArrowRight className="h-3 w-3 text-[var(--text-muted)]" strokeWidth={1.5} aria-hidden="true" />
                      <span className="inline-flex items-center gap-1">
                        <span
                          className="h-1.5 w-1.5 rounded-full"
                          style={{ backgroundColor: getBankAccent(edge.receiver_bank) }}
                          aria-hidden="true"
                        />
                        {edge.receiver_bank.replace('BANK_', 'Bank ')}
                      </span>
                      <span
                        className="ml-1 rounded border px-1.5 py-0.5 text-xs font-medium"
                        style={
                          edge.is_cross_bank
                            ? {
                                color: 'var(--warning)',
                                backgroundColor: 'var(--warning-bg)',
                                borderColor: 'var(--warning-border)',
                              }
                            : {
                                color: 'var(--neutral-badge-text)',
                                backgroundColor: 'var(--neutral-badge-bg)',
                                borderColor: 'var(--neutral-badge-border)',
                              }
                        }
                      >
                        {edge.is_cross_bank ? 'Interbank' : 'Intrabank'}
                      </span>
                    </div>
                  </td>

                  <td className="whitespace-nowrap px-4 py-3">
                    <span
                      className="inline-block rounded border px-2 py-0.5 text-xs font-medium"
                      style={
                        edge.rail === 'ATM_CASH'
                          ? {
                              color: 'var(--danger)',
                              backgroundColor: 'var(--danger-bg)',
                              borderColor: 'var(--danger-border)',
                            }
                          : {
                              color: 'var(--neutral-badge-text)',
                              backgroundColor: 'var(--neutral-badge-bg)',
                              borderColor: 'var(--neutral-badge-border)',
                            }
                      }
                    >
                      {edge.rail}
                    </span>
                  </td>

                  <td className="whitespace-nowrap px-4 py-3 text-right font-mono-num text-sm font-medium text-[var(--text-primary)]">
                    {formatINR(edge.amount_inr)}
                  </td>

                  <td className="whitespace-nowrap px-4 py-3 text-right font-mono-num text-sm text-[var(--text-secondary)]">
                    {formatDwell(edge.hop_delta_sec, { showPlus: true, zeroLabel: 'Origin' })}
                  </td>

                  <td className="px-4 py-3">
                    <div className="flex items-center gap-2">
                      <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-[var(--bg-active)]">
                        <div
                          className="h-full rounded-full"
                          style={{
                            width: `${Math.max(4, sharePct)}%`,
                            backgroundColor:
                              edge.rail === 'ATM_CASH'
                                ? 'var(--danger-bar)'
                                : edge.is_cross_bank
                                  ? 'var(--warning-bar)'
                                  : 'var(--accent)',
                          }}
                        />
                      </div>
                      <span className="font-mono-num w-9 text-right text-xs text-[var(--text-secondary)]">
                        {sharePct}%
                      </span>
                    </div>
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
