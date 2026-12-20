import { useEffect, useState } from 'react';
import {
  Check,
  Copy,
  Download,
  FileJson,
  FileText,
  Fingerprint,
  Loader2,
  X,
} from 'lucide-react';
import type { ExportResponse } from '../types';
import { fetchExportEvidence } from '../lib/api';
import { formatTimestampFull } from '../lib/format';

export interface ExportModalProps {
  ringId: string;
  isOpen: boolean;
  onClose: () => void;
}

function triggerDownload(filename: string, content: string, mimeType: string) {
  const blob = new Blob([content], { type: mimeType });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
}

export function ExportModal({ ringId, isOpen, onClose }: ExportModalProps) {
  const [data, setData] = useState<ExportResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (!isOpen) return;
    let active = true;
    setLoading(true);
    setError(null);
    fetchExportEvidence(ringId)
      .then((res) => {
        if (active) setData(res);
      })
      .catch((err) => {
        if (active) setError(err instanceof Error ? err.message : 'Export failed');
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => {
      active = false;
      window.removeEventListener('keydown', onKeyDown);
    };
  }, [isOpen, ringId, onClose]);

  const handleCopy = async () => {
    if (!data) return;
    try {
      await navigator.clipboard.writeText(data.narrative_text);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      // Clipboard API fallback ignored if denied
    }
  };

  if (!isOpen) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-3 sm:p-6"
      role="dialog"
      aria-modal="true"
      aria-labelledby="sar-modal-title"
      onClick={onClose}
    >
      <div
        className="overlay-panel flex max-h-[90vh] w-full max-w-3xl flex-col overflow-hidden rounded-xl border border-[var(--border-ui)] bg-[var(--bg-surface)]"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-4 border-b border-[var(--border-subtle)] px-5 py-4">
          <div>
            <h3 id="sar-modal-title" className="text-lg font-semibold text-[var(--text-primary)]">
              Suspicious Activity Report — <span className="font-mono-num">{ringId}</span>
            </h3>
            <p className="mt-0.5 text-xs text-[var(--text-muted)]">
              Plain-text regulatory narrative (Who, What, When, Where, Why, How) and SHA-256 audit snapshot.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="btn-ghost h-8 w-8 rounded-md p-0"
            aria-label="Close SAR export dialog"
          >
            <X className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-5">
          {loading ? (
            <div className="flex flex-col items-center justify-center gap-2 py-14 text-sm text-[var(--text-muted)]">
              <Loader2 className="h-5 w-5 animate-spin" strokeWidth={1.75} aria-hidden="true" />
              <span>Generating SAR narrative and audit trail...</span>
            </div>
          ) : error ? (
            <div
              role="alert"
              className="rounded-lg border border-[var(--danger-border)] bg-[var(--danger-bg)] p-4 text-sm text-[var(--danger)]"
            >
              Error generating evidence package: {error}
            </div>
          ) : data ? (
            <>
              <div className="well-surface mb-4 flex flex-col justify-between gap-2 px-3.5 py-2.5 text-xs sm:flex-row sm:items-center">
                <div className="flex min-w-0 items-center gap-2">
                  <Fingerprint
                    className="h-4 w-4 shrink-0 text-[var(--success)]"
                    strokeWidth={1.75}
                    aria-hidden="true"
                  />
                  <span className="shrink-0 font-medium text-[var(--text-secondary)]">SHA-256:</span>
                  <span className="font-mono-num truncate text-[var(--text-primary)]">
                    {data.sha256_checksum}
                  </span>
                </div>
                <span className="font-mono-num shrink-0 text-[var(--text-muted)]">
                  {formatTimestampFull(data.generated_at_iso)}
                </span>
              </div>

              <div className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] p-4 sm:p-5">
                <div className="mb-3 flex items-center gap-1.5 border-b border-[var(--border-subtle)] pb-2 text-xs font-medium text-[var(--text-muted)]">
                  <FileText className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                  <span>Plain-text narrative (no embedded tables)</span>
                </div>
                <pre className="whitespace-pre-wrap break-words font-mono-num text-xs leading-relaxed text-[var(--text-primary)] sm:text-[13px]">
                  {data.narrative_text}
                </pre>
              </div>
            </>
          ) : null}
        </div>

        <div className="flex flex-wrap items-center justify-end gap-2 border-t border-[var(--border-subtle)] bg-[var(--bg-subtle)] px-5 py-3.5">
          <button
            type="button"
            disabled={!data}
            onClick={handleCopy}
            className="btn-secondary h-9 px-3"
          >
            {copied ? (
              <>
                <Check className="h-4 w-4 text-[var(--success)]" strokeWidth={2} aria-hidden="true" />
                <span>Copied</span>
              </>
            ) : (
              <>
                <Copy className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                <span>Copy narrative</span>
              </>
            )}
          </button>

          <button
            type="button"
            disabled={!data}
            onClick={() => {
              if (!data) return;
              triggerDownload(
                `${data.ring_id}_SAR_Narrative.txt`,
                `${data.narrative_text}\n\nSHA-256 Checksum: ${data.sha256_checksum}\nGenerated At: ${data.generated_at_iso}\n`,
                'text/plain;charset=utf-8',
              );
            }}
            className="btn-secondary h-9 px-3"
          >
            <Download className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
            <span>Download .txt</span>
          </button>

          <button
            type="button"
            disabled={!data}
            onClick={() => {
              if (!data) return;
              triggerDownload(
                `${data.ring_id}_Audit_Trail.json`,
                JSON.stringify(
                  {
                    ring_id: data.ring_id,
                    generated_at_iso: data.generated_at_iso,
                    sha256_checksum: data.sha256_checksum,
                    audit_trail_snapshot: data.audit_trail_snapshot,
                  },
                  null,
                  2,
                ),
                'application/json;charset=utf-8',
              );
            }}
            className="btn-primary h-9 px-3.5"
          >
            <FileJson className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
            <span>Download audit JSON</span>
          </button>
        </div>
      </div>
    </div>
  );
}
