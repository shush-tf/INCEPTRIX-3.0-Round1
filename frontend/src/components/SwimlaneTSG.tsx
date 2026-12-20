import { useMemo, useState } from 'react';
import { Box, Layers, ZoomIn, ZoomOut } from 'lucide-react';
import type { EnrichedAccount, RingDetail, ThemeMode, TransactionEdge } from '../types';
import type { ViewportProfile } from '../lib/useViewportProfile';
import {
  formatCompactINR,
  formatDwell,
  formatINR,
  formatRoleLabel,
  formatTimestampShort,
  getBankAccent,
  getRiskTone,
} from '../lib/format';
import { InteractiveTSGCanvas3D } from '../three/InteractiveTSGCanvas3D';

export interface SwimlaneTSGProps {
  ring: RingDetail;
  theme: ThemeMode;
  mode: '2d' | '3d';
  onModeChange: (mode: '2d' | '3d') => void;
  selectedAccountId: string | null;
  selectedEdgeId: string | null;
  onSelectAccount: (accountId: string) => void;
  onSelectEdge: (txId: string) => void;
  viewport: ViewportProfile;
}

const LANE_LABEL_WIDTH = 148;
const LANE_HEIGHT = 122;
const HEADER_HEIGHT = 48;
const PADDING_RIGHT = 64;
const NODE_W = 148;
const NODE_H = 68;
const RETURN_GUTTER = 68;

export function SwimlaneTSG({
  ring,
  theme,
  mode,
  onModeChange,
  selectedAccountId,
  selectedEdgeId,
  onSelectAccount,
  onSelectEdge,
  viewport,
}: SwimlaneTSGProps) {
  const [zoom, setZoom] = useState(1);
  const [hoveredEdge, setHoveredEdge] = useState<{
    edge: TransactionEdge;
    x: number;
    y: number;
  } | null>(null);

  const banks = ring.banks.length > 0 ? ring.banks : ring.all_banks;
  const sortedAccounts = useMemo(
    () => [...ring.accounts].sort((a, b) => a.chronological_rank - b.chronological_rank),
    [ring.accounts],
  );

  const colStep = 196;
  const svgWidth = Math.max(
    820,
    LANE_LABEL_WIDTH + sortedAccounts.length * colStep + PADDING_RIGHT,
  );
  const lanesBottomY = HEADER_HEIGHT + Math.max(1, banks.length) * LANE_HEIGHT;

  const nodeCoords = useMemo(() => {
    const bankRowMap = new Map<string, number>();
    banks.forEach((b, i) => bankRowMap.set(b, i));

    const map = new Map<
      string,
      { cx: number; cy: number; x: number; y: number; account: EnrichedAccount }
    >();

    sortedAccounts.forEach((acc, colIdx) => {
      const row = bankRowMap.get(acc.bank_id) ?? 0;
      const cx = LANE_LABEL_WIDTH + 98 + colIdx * colStep;
      const cy = HEADER_HEIGHT + row * LANE_HEIGHT + LANE_HEIGHT / 2;
      map.set(acc.account_id, {
        cx,
        cy,
        x: cx - NODE_W / 2,
        y: cy - NODE_H / 2,
        account: acc,
      });
    });

    return map;
  }, [banks, sortedAccounts]);

  // Identify return / backward edges so we allocate a clean bottom gutter with zero collisions
  const returnEdgeIds = useMemo(() => {
    const set = new Set<string>();
    for (const edge of ring.edges) {
      const s = nodeCoords.get(edge.sender_id);
      const r = nodeCoords.get(edge.receiver_id);
      if (s && r && r.cx < s.cx) {
        set.add(edge.tx_id);
      }
    }
    return set;
  }, [ring.edges, nodeCoords]);

  const svgHeight = lanesBottomY + (returnEdgeIds.size > 0 ? RETURN_GUTTER + 16 : 20);

  const maxAmount = useMemo(
    () => Math.max(1, ...ring.edges.map((e) => e.amount_inr)),
    [ring.edges],
  );

  const selectedEdgeObj = useMemo(
    () => ring.edges.find((e) => e.tx_id === selectedEdgeId) ?? null,
    [ring.edges, selectedEdgeId],
  );

  return (
    <section className="card-surface p-4 sm:p-5" aria-labelledby="tsg-heading">
      <div className="mb-4 flex flex-col justify-between gap-3 border-b border-[var(--border-subtle)] pb-3.5 sm:flex-row sm:items-center">
        <div>
          <h2 id="tsg-heading" className="text-base font-semibold text-[var(--text-primary)]">
            Horizontal Bank Swimlane Graph
          </h2>
          <p className="mt-0.5 text-xs text-[var(--text-muted)]">
            Chronological left-to-right transfer sequence. Cycle return arcs route cleanly below lanes to prevent label overlap.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {mode === '2d' && (
            <div className="inline-flex items-center rounded-md border border-[var(--border-ui)] bg-[var(--bg-surface)]">
              <button
                type="button"
                onClick={() => setZoom((z) => Math.max(0.75, Number((z - 0.15).toFixed(2))))}
                className="btn-ghost h-8 w-8 rounded-r-none p-0"
                aria-label="Zoom out swimlane diagram"
              >
                <ZoomOut className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
              </button>
              <button
                type="button"
                onClick={() => setZoom(1)}
                className="font-mono-num h-8 border-x border-[var(--border-subtle)] px-2 text-xs font-medium text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
                aria-label="Reset swimlane zoom to 100%"
              >
                {Math.round(zoom * 100)}%
              </button>
              <button
                type="button"
                onClick={() => setZoom((z) => Math.min(1.5, Number((z + 0.15).toFixed(2))))}
                className="btn-ghost h-8 w-8 rounded-l-none p-0"
                aria-label="Zoom in swimlane diagram"
              >
                <ZoomIn className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
              </button>
            </div>
          )}

          <div
            className="inline-flex items-center gap-1 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-subtle)] p-0.5"
            role="group"
            aria-label="Graph visualization mode"
          >
            <button
              type="button"
              aria-pressed={mode === '2d'}
              onClick={() => onModeChange('2d')}
              className={`inline-flex items-center gap-1.5 rounded px-2.5 py-1 text-xs font-medium transition-colors ${
                mode === '2d'
                  ? 'bg-[var(--bg-surface)] text-[var(--text-primary)] shadow-sm'
                  : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
              }`}
            >
              <Layers className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
              <span>2D Swimlanes</span>
            </button>
            <button
              type="button"
              aria-pressed={mode === '3d'}
              onClick={() => onModeChange('3d')}
              className={`inline-flex items-center gap-1.5 rounded px-2.5 py-1 text-xs font-medium transition-colors ${
                mode === '3d'
                  ? 'bg-[var(--bg-surface)] text-[var(--text-primary)] shadow-sm'
                  : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
              }`}
            >
              <Box className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
              <span>3D Stage</span>
            </button>
          </div>
        </div>
      </div>

      {mode === '3d' ? (
        <InteractiveTSGCanvas3D
          ring={ring}
          theme={theme}
          selectedAccountId={selectedAccountId}
          selectedEdgeId={selectedEdgeId}
          onSelectAccount={onSelectAccount}
          onSelectEdge={onSelectEdge}
          viewport={viewport}
        />
      ) : (
        <div className="relative">
          {/* Clear Edge & Node Legend */}
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2 text-xs text-[var(--text-muted)]">
            <div className="flex flex-wrap items-center gap-4">
              <span className="inline-flex items-center gap-1.5 text-[var(--text-secondary)]">
                <span className="inline-block h-0.5 w-4 bg-[var(--accent)]" aria-hidden="true" />
                Forward transfer
              </span>
              <span className="inline-flex items-center gap-1.5 text-[var(--text-secondary)]">
                <span
                  className="inline-block h-0 w-4 border-t-2 border-dashed border-[var(--danger-bar)]"
                  aria-hidden="true"
                />
                Cycle / return edge
              </span>
            </div>
            <div className="flex flex-wrap items-center gap-4">
              <span className="inline-flex items-center gap-1.5">
                <span className="h-2 w-2 rounded-full bg-[var(--danger-bar)]" aria-hidden="true" />
                High risk
              </span>
              <span className="inline-flex items-center gap-1.5">
                <span className="h-2 w-2 rounded-full bg-[var(--warning-bar)]" aria-hidden="true" />
                Medium risk
              </span>
              <span className="inline-flex items-center gap-1.5">
                <span className="h-2 w-2 rounded-full bg-[var(--success-bar)]" aria-hidden="true" />
                Low risk / source
              </span>
            </div>
          </div>

          <div className="relative overflow-x-auto rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)]">
            <div style={{ width: `${svgWidth * zoom}px`, minWidth: '100%' }}>
              <svg
                viewBox={`0 0 ${svgWidth} ${svgHeight}`}
                width="100%"
                height={svgHeight * zoom}
                className="block select-none"
                role="img"
                aria-label={`Horizontal bank swimlane graph for ${ring.ring_id}`}
              >
                <defs>
                  <marker
                    id="tsg-arrow-forward"
                    viewBox="0 0 10 10"
                    refX="8"
                    refY="5"
                    markerWidth="6"
                    markerHeight="6"
                    orient="auto-start-reverse"
                  >
                    <path d="M 0 1.5 L 8.5 5 L 0 8.5 z" fill="var(--accent)" />
                  </marker>
                  <marker
                    id="tsg-arrow-return"
                    viewBox="0 0 10 10"
                    refX="8"
                    refY="5"
                    markerWidth="6"
                    markerHeight="6"
                    orient="auto-start-reverse"
                  >
                    <path d="M 0 1.5 L 8.5 5 L 0 8.5 z" fill="var(--danger-bar)" />
                  </marker>
                </defs>

                {/* Header Band */}
                <rect x={0} y={0} width={svgWidth} height={HEADER_HEIGHT} fill="var(--bg-subtle)" />
                <line
                  x1={0}
                  y1={HEADER_HEIGHT}
                  x2={svgWidth}
                  y2={HEADER_HEIGHT}
                  stroke="var(--border-subtle)"
                  strokeWidth={1}
                />
                <text
                  x={16}
                  y={29}
                  fill="var(--text-secondary)"
                  fontSize="12"
                  fontFamily="Plus Jakarta Sans, sans-serif"
                  fontWeight={600}
                >
                  Bank lane
                </text>

                {sortedAccounts.map((acc, idx) => {
                  const cx = LANE_LABEL_WIDTH + 98 + idx * colStep;
                  return (
                    <g key={`col-${acc.account_id}`}>
                      <line
                        x1={cx}
                        y1={HEADER_HEIGHT}
                        x2={cx}
                        y2={lanesBottomY}
                        stroke="var(--border-subtle)"
                        strokeDasharray="3 4"
                        strokeWidth={1}
                      />
                      <text
                        x={cx}
                        y={20}
                        textAnchor="middle"
                        fill="var(--text-secondary)"
                        fontSize="12"
                        fontFamily="IBM Plex Mono, monospace"
                        fontWeight={600}
                      >
                        T+{idx}
                      </text>
                      <text
                        x={cx}
                        y={37}
                        textAnchor="middle"
                        fill="var(--text-muted)"
                        fontSize="12"
                        fontFamily="IBM Plex Mono, monospace"
                      >
                        {formatTimestampShort(acc.first_seen_iso)}
                      </text>
                    </g>
                  );
                })}

                {/* Bank Swimlanes */}
                {banks.map((bankId, rowIdx) => {
                  const yTop = HEADER_HEIGHT + rowIdx * LANE_HEIGHT;
                  const accent = getBankAccent(bankId);
                  const isExternal =
                    ring.silo_context.active && ring.silo_context.silo_bank !== bankId;

                  return (
                    <g key={`lane-${bankId}`}>
                      <rect
                        x={0}
                        y={yTop}
                        width={svgWidth}
                        height={LANE_HEIGHT}
                        fill={rowIdx % 2 === 0 ? 'var(--bg-surface)' : 'var(--bg-canvas)'}
                      />
                      <rect x={0} y={yTop} width={4} height={LANE_HEIGHT} fill={accent} opacity={isExternal ? 0.5 : 1} />
                      <line
                        x1={LANE_LABEL_WIDTH}
                        y1={yTop}
                        x2={LANE_LABEL_WIDTH}
                        y2={yTop + LANE_HEIGHT}
                        stroke="var(--border-subtle)"
                        strokeWidth={1}
                      />
                      <line
                        x1={0}
                        y1={yTop + LANE_HEIGHT}
                        x2={svgWidth}
                        y2={yTop + LANE_HEIGHT}
                        stroke="var(--border-subtle)"
                        strokeWidth={1}
                      />
                      <text
                        x={16}
                        y={yTop + LANE_HEIGHT / 2 - 4}
                        fill="var(--text-primary)"
                        fontSize="13"
                        fontFamily="Plus Jakarta Sans, sans-serif"
                        fontWeight={600}
                      >
                        {bankId.replace('BANK_', 'Bank ')}
                      </text>
                      <text
                        x={16}
                        y={yTop + LANE_HEIGHT / 2 + 16}
                        fill={isExternal ? 'var(--danger)' : 'var(--text-muted)'}
                        fontSize="12"
                        fontFamily="Plus Jakarta Sans, sans-serif"
                      >
                        {isExternal
                          ? 'External stub'
                          : ring.silo_context.active
                            ? 'Active silo'
                            : `${ring.accounts.filter((a) => a.bank_id === bankId).length} accts`}
                      </text>
                    </g>
                  );
                })}

                {/* Forward Edges (drawn behind nodes) */}
                {ring.edges.map((edge) => {
                  const s = nodeCoords.get(edge.sender_id);
                  const r = nodeCoords.get(edge.receiver_id);
                  if (!s || !r || returnEdgeIds.has(edge.tx_id)) return null;

                  const startX = s.x + NODE_W;
                  const startY = s.cy;
                  const endX = r.x;
                  const endY = r.cy;
                  const dx = Math.abs(endX - startX);
                  const ctrlOffset = Math.max(40, dx * 0.4);
                  const archY = s.cy === r.cy ? -24 : 0;

                  const d = `M ${startX} ${startY} C ${startX + ctrlOffset} ${startY + archY}, ${endX - ctrlOffset} ${endY + archY}, ${endX} ${endY}`;
                  const midX = (startX + endX) / 2;
                  const midY = (startY + endY) / 2 + archY * 0.72;

                  const isSelected = selectedEdgeId === edge.tx_id;
                  const isConnectedToSelectedAcc =
                    selectedAccountId === edge.sender_id ||
                    selectedAccountId === edge.receiver_id;
                  const isStub = ring.silo_context.active && edge.is_external_stub_edge;
                  const strokeWidth = 1.6 + (edge.amount_inr / maxAmount) * 2;
                  const useDanger = isSelected || isStub;

                  return (
                    <g
                      key={edge.tx_id}
                      className="cursor-pointer"
                      onClick={() => onSelectEdge(edge.tx_id)}
                      onMouseEnter={() => setHoveredEdge({ edge, x: midX, y: midY })}
                      onMouseLeave={() => setHoveredEdge(null)}
                    >
                      <path d={d} fill="none" stroke="transparent" strokeWidth={18} />
                      <path
                        d={d}
                        fill="none"
                        stroke={useDanger ? 'var(--danger-bar)' : 'var(--accent)'}
                        strokeWidth={isSelected || isConnectedToSelectedAcc ? strokeWidth + 1 : strokeWidth}
                        strokeDasharray={isStub ? '6 4' : undefined}
                        opacity={selectedEdgeId && !isSelected ? 0.3 : 0.88}
                        markerEnd={useDanger ? 'url(#tsg-arrow-return)' : 'url(#tsg-arrow-forward)'}
                      />
                      <rect
                        x={midX - 42}
                        y={midY - 19}
                        width={84}
                        height={36}
                        rx={5}
                        fill="var(--bg-surface)"
                        stroke={useDanger ? 'var(--danger-border)' : 'var(--border-ui)'}
                        strokeWidth={1}
                      />
                      <text
                        x={midX}
                        y={midY - 4}
                        textAnchor="middle"
                        fill={useDanger ? 'var(--danger)' : 'var(--text-primary)'}
                        fontSize="12"
                        fontFamily="IBM Plex Mono, monospace"
                        fontWeight={600}
                      >
                        {formatCompactINR(edge.amount_inr)}
                      </text>
                      <text
                        x={midX}
                        y={midY + 12}
                        textAnchor="middle"
                        fill="var(--text-muted)"
                        fontSize="12"
                        fontFamily="IBM Plex Mono, monospace"
                      >
                        {formatDwell(edge.hop_delta_sec, { showPlus: true, zeroLabel: 'Origin' })}
                      </text>
                    </g>
                  );
                })}

                {/* Cycle / Return Edges (routed cleanly below bottom lane — ZERO collisions!) */}
                {ring.edges.map((edge, idx) => {
                  if (!returnEdgeIds.has(edge.tx_id)) return null;
                  const s = nodeCoords.get(edge.sender_id);
                  const r = nodeCoords.get(edge.receiver_id);
                  if (!s || !r) return null;

                  const gutterY = lanesBottomY + 26 + ((idx % 2) * 14);
                  const startX = s.cx;
                  const startY = s.y + NODE_H;
                  const endX = r.cx;
                  const endY = r.y + NODE_H;
                  const midX = (startX + endX) / 2;

                  // Smooth rounded return path dropping to bottom gutter and returning upward
                  const d = `M ${startX} ${startY} L ${startX} ${gutterY - 10} Q ${startX} ${gutterY} ${startX - 10} ${gutterY} L ${endX + 10} ${gutterY} Q ${endX} ${gutterY} ${endX} ${gutterY - 10} L ${endX} ${endY + 3}`;

                  const isSelected = selectedEdgeId === edge.tx_id;

                  return (
                    <g
                      key={edge.tx_id}
                      className="cursor-pointer"
                      onClick={() => onSelectEdge(edge.tx_id)}
                      onMouseEnter={() => setHoveredEdge({ edge, x: midX, y: gutterY - 8 })}
                      onMouseLeave={() => setHoveredEdge(null)}
                    >
                      <path d={d} fill="none" stroke="transparent" strokeWidth={18} />
                      <path
                        d={d}
                        fill="none"
                        stroke="var(--danger-bar)"
                        strokeWidth={isSelected ? 3 : 2}
                        strokeDasharray="6 4"
                        markerEnd="url(#tsg-arrow-return)"
                      />
                      <rect
                        x={midX - 88}
                        y={gutterY - 14}
                        width={176}
                        height={28}
                        rx={5}
                        fill="var(--danger-bg)"
                        stroke="var(--danger-border)"
                        strokeWidth={1}
                      />
                      <text
                        x={midX}
                        y={gutterY + 4}
                        textAnchor="middle"
                        fill="var(--danger)"
                        fontSize="12"
                        fontFamily="IBM Plex Mono, monospace"
                        fontWeight={600}
                      >
                        ↺ {formatCompactINR(edge.amount_inr)} · {formatDwell(edge.hop_delta_sec, { showPlus: true })}
                      </text>
                    </g>
                  );
                })}

                {/* Account Nodes (always on top of edge lines) */}
                {sortedAccounts.map((acc) => {
                  const pos = nodeCoords.get(acc.account_id);
                  if (!pos) return null;

                  const isSelected = selectedAccountId === acc.account_id;
                  const riskTone = getRiskTone(acc.risk_score);
                  const barColor = acc.is_external_stub
                    ? 'var(--danger-bar)'
                    : riskTone === 'critical'
                      ? 'var(--danger-bar)'
                      : riskTone === 'warning'
                        ? 'var(--warning-bar)'
                        : 'var(--success-bar)';
                  const scoreTextColor = acc.is_external_stub
                    ? 'var(--danger)'
                    : riskTone === 'critical'
                      ? 'var(--danger)'
                      : riskTone === 'warning'
                        ? 'var(--warning)'
                        : 'var(--success)';

                  return (
                    <g
                      key={acc.account_id}
                      className="cursor-pointer"
                      role="button"
                      tabIndex={0}
                      aria-label={`Select account ${acc.account_id}, risk score ${acc.risk_score.toFixed(2)}`}
                      onClick={() => onSelectAccount(acc.account_id)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' || e.key === ' ') {
                          e.preventDefault();
                          onSelectAccount(acc.account_id);
                        }
                      }}
                    >
                      <rect
                        x={pos.x}
                        y={pos.y}
                        width={NODE_W}
                        height={NODE_H}
                        rx={6}
                        fill="var(--bg-surface)"
                        stroke={
                          isSelected
                            ? 'var(--accent)'
                            : acc.is_external_stub
                              ? 'var(--danger-bar)'
                              : 'var(--border-ui)'
                        }
                        strokeWidth={isSelected ? 2 : 1}
                        strokeDasharray={acc.is_external_stub ? '5 3' : undefined}
                      />
                      <rect x={pos.x + 1} y={pos.y + 1} width={NODE_W - 2} height={4} rx={2} fill={barColor} />
                      <text
                        x={pos.x + 10}
                        y={pos.y + 26}
                        fill="var(--text-primary)"
                        fontSize="12.5"
                        fontFamily="IBM Plex Mono, monospace"
                        fontWeight={600}
                      >
                        {acc.account_id}
                      </text>
                      <text
                        x={pos.x + NODE_W - 10}
                        y={pos.y + 26}
                        textAnchor="end"
                        fill={scoreTextColor}
                        fontSize="12"
                        fontFamily="IBM Plex Mono, monospace"
                        fontWeight={600}
                      >
                        {acc.risk_score.toFixed(2)}
                      </text>
                      <text
                        x={pos.x + 10}
                        y={pos.y + 44}
                        fill="var(--text-secondary)"
                        fontSize="12"
                        fontFamily="Plus Jakarta Sans, sans-serif"
                      >
                        {acc.is_external_stub ? 'External stub' : formatRoleLabel(acc.role_hint)}
                      </text>
                      <text
                        x={pos.x + 10}
                        y={pos.y + 60}
                        fill="var(--text-muted)"
                        fontSize="12"
                        fontFamily="IBM Plex Mono, monospace"
                      >
                        {acc.is_external_stub ? '1-hop' : `${Math.round(acc.taint_share * 100)}% taint`}
                      </text>
                    </g>
                  );
                })}
              </svg>
            </div>

            {hoveredEdge && (
              <div
                className="overlay-panel pointer-events-none absolute z-20 rounded-lg border border-[var(--border-ui)] bg-[var(--bg-surface)] px-3 py-2 text-xs"
                style={{
                  left: Math.min(Math.max(12, hoveredEdge.x * zoom - 95), 560),
                  top: Math.max(12, hoveredEdge.y * zoom - 84),
                }}
              >
                <div className="flex items-center justify-between gap-4 font-mono-num font-semibold text-[var(--text-primary)]">
                  <span>{hoveredEdge.edge.tx_id}</span>
                  <span>{formatINR(hoveredEdge.edge.amount_inr)}</span>
                </div>
                <div className="mt-0.5 text-[var(--text-secondary)]">
                  <span className="font-mono-num">{hoveredEdge.edge.sender_id}</span> →{' '}
                  <span className="font-mono-num">{hoveredEdge.edge.receiver_id}</span>
                </div>
                <div className="mt-1 flex items-center gap-2">
                  <span className="rounded border border-[var(--border-subtle)] bg-[var(--bg-subtle)] px-1.5 py-0.5 text-xs font-medium text-[var(--text-secondary)]">
                    {hoveredEdge.edge.rail}
                  </span>
                  <span className="font-mono-num text-[var(--warning)]">
                    {formatDwell(hoveredEdge.edge.hop_delta_sec, { showPlus: true, zeroLabel: 'Origin' })}
                  </span>
                </div>
              </div>
            )}
          </div>

          {selectedEdgeObj && (
            <div className="well-surface mt-3 flex flex-wrap items-center justify-between gap-2 px-3.5 py-2.5 text-xs">
              <div className="text-[var(--text-secondary)]">
                Selected transfer:{' '}
                <span className="font-mono-num font-semibold text-[var(--text-primary)]">
                  {selectedEdgeObj.tx_id}
                </span>{' '}
                · <span className="font-mono-num">{selectedEdgeObj.sender_id}</span> →{' '}
                <span className="font-mono-num">{selectedEdgeObj.receiver_id}</span>
              </div>
              <div className="flex items-center gap-2.5">
                <span className="font-mono-num font-semibold text-[var(--text-primary)]">
                  {formatINR(selectedEdgeObj.amount_inr)}
                </span>
                <span className="rounded border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-1.5 py-0.5 text-xs font-medium text-[var(--text-secondary)]">
                  {selectedEdgeObj.rail}
                </span>
                <span className="font-mono-num text-[var(--warning)]">
                  {formatDwell(selectedEdgeObj.hop_delta_sec, { showPlus: true, zeroLabel: 'Origin' })}
                </span>
              </div>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
