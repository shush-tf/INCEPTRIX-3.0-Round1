import { CheckCircle2, Eye, KeyRound, Lock, ShieldAlert } from 'lucide-react';
import type { ActionBand } from '../types';
import { formatActionBandLabel, getActionBandTone } from '../lib/format';

export interface ActionBandBadgeProps {
  band: ActionBand;
}

export function ActionBandBadge({ band }: ActionBandBadgeProps) {
  const tone = getActionBandTone(band);
  const normalized = String(band).toUpperCase();

  const Icon = normalized.includes('FREEZE')
    ? Lock
    : normalized.includes('MFA')
      ? KeyRound
      : normalized.includes('LIEN')
        ? ShieldAlert
        : normalized.includes('MONITOR') || normalized.includes('REVIEW') || normalized.includes('EDD')
          ? Eye
          : CheckCircle2;

  const style =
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
        : tone === 'neutral'
          ? {
              color: 'var(--neutral-badge-text)',
              backgroundColor: 'var(--neutral-badge-bg)',
              borderColor: 'var(--neutral-badge-border)',
            }
          : {
              color: 'var(--success)',
              backgroundColor: 'var(--success-bg)',
              borderColor: 'var(--success-border)',
            };

  return (
    <span
      className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-md border px-2 py-0.5 text-xs font-semibold leading-4"
      style={style}
    >
      <Icon className="h-3.5 w-3.5 shrink-0" strokeWidth={1.75} aria-hidden="true" />
      <span>{formatActionBandLabel(band)}</span>
    </span>
  );
}
