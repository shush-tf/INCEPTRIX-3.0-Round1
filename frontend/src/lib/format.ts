import type { ActionBand } from '../types';

const INSTITUTIONAL_BANK_DOTS = [
  '#2563EB', // BANK_A: Blue
  '#6366F1', // BANK_B: Indigo
  '#0D9488', // BANK_C: Teal
  '#7C3AED', // BANK_D: Violet
  '#475569', // BANK_E: Slate
  '#0891B2', // BANK_F: Cyan
] as const;

const KNOWN_BANKS: Record<string, string> = {
  BANK_A: '#2563EB',
  BANK_B: '#6366F1',
  BANK_C: '#0D9488',
  BANK_D: '#7C3AED',
  BANK_E: '#475569',
  BANK_F: '#0891B2',
};

export function getBankAccent(bankId: string): string {
  const normalized = (bankId || '').trim().toUpperCase();
  if (KNOWN_BANKS[normalized]) {
    return KNOWN_BANKS[normalized];
  }
  let hash = 0;
  for (let i = 0; i < normalized.length; i += 1) {
    hash = (hash * 31 + normalized.charCodeAt(i)) >>> 0;
  }
  return INSTITUTIONAL_BANK_DOTS[hash % INSTITUTIONAL_BANK_DOTS.length];
}

export function formatINR(amount: number, showDecimals = false): string {
  const safe = Number.isFinite(amount) ? amount : 0;
  const sign = safe < 0 ? '-' : '';
  const absVal = Math.abs(safe);
  const fixed = showDecimals ? absVal.toFixed(2) : Math.round(absVal).toString();
  const [intPartRaw, decPart] = fixed.split('.');
  let intPart = intPartRaw;
  if (intPart.length > 3) {
    const last3 = intPart.slice(-3);
    let rest = intPart.slice(0, -3);
    const groups: string[] = [];
    while (rest.length > 2) {
      groups.push(rest.slice(-2));
      rest = rest.slice(0, -2);
    }
    if (rest.length > 0) {
      groups.push(rest);
    }
    intPart = `${groups.reverse().join(',')},${last3}`;
  }
  return showDecimals ? `${sign}₹${intPart}.${decPart}` : `${sign}₹${intPart}`;
}

export function formatCompactINR(amount: number): string {
  const absVal = Math.abs(amount);
  const sign = amount < 0 ? '-' : '';
  if (absVal >= 1e7) {
    return `${sign}₹${(absVal / 1e7).toFixed(2)} Cr`;
  }
  if (absVal >= 1e5) {
    return `${sign}₹${(absVal / 1e5).toFixed(2)} L`;
  }
  return formatINR(amount);
}

export function formatDwell(seconds: number, options?: { showPlus?: boolean; zeroLabel?: string }): string {
  const sec = Math.max(0, Math.round(Number.isFinite(seconds) ? seconds : 0));
  if (sec === 0) return options?.zeroLabel ?? '< 1s';
  const prefix = options?.showPlus ? '+' : '';
  if (sec < 60) return `${prefix}${sec}s`;
  const mins = Math.floor(sec / 60);
  const remSec = sec % 60;
  if (mins < 60) {
    return remSec > 0 ? `${prefix}${mins}m ${remSec}s` : `${prefix}${mins}m`;
  }
  const hours = Math.floor(mins / 60);
  const remMin = mins % 60;
  return remMin > 0 ? `${prefix}${hours}h ${remMin}m` : `${prefix}${hours}h`;
}

export function formatTimestampShort(iso: string): string {
  if (!iso) return '--:--:--';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const hh = String(d.getUTCHours()).padStart(2, '0');
  const mm = String(d.getUTCMinutes()).padStart(2, '0');
  const ss = String(d.getUTCSeconds()).padStart(2, '0');
  return `${hh}:${mm}:${ss}Z`;
}

export function formatTimestampFull(iso: string): string {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const yyyy = d.getUTCFullYear();
  const mo = String(d.getUTCMonth() + 1).padStart(2, '0');
  const dd = String(d.getUTCDate()).padStart(2, '0');
  return `${yyyy}-${mo}-${dd} ${formatTimestampShort(iso)}`;
}

export function formatPercent(ratio: number, digits = 1): string {
  const safe = Number.isFinite(ratio) ? ratio : 0;
  return `${(safe * 100).toFixed(digits)}%`;
}

export function getRiskTone(score: number): 'critical' | 'warning' | 'clean' {
  if (score >= 0.85) return 'critical';
  if (score >= 0.65) return 'warning';
  return 'clean';
}

export function getActionBandTone(band: ActionBand): 'critical' | 'warning' | 'neutral' | 'clean' {
  const normalized = String(band).toUpperCase();
  if (normalized.includes('FREEZE')) return 'critical';
  if (normalized.includes('LIEN') || normalized.includes('MFA')) return 'warning';
  if (normalized.includes('MONITOR') || normalized.includes('REVIEW') || normalized.includes('EDD')) {
    return 'neutral';
  }
  return 'clean';
}

export function formatActionBandLabel(band: ActionBand): string {
  switch (String(band).toUpperCase()) {
    case 'FREEZE_RECOMMENDED':
      return 'Freeze recommended';
    case 'TARGETED_LIEN':
      return 'Targeted lien';
    case 'CONTEXTUAL_MFA':
      return 'Contextual MFA';
    case 'ENHANCED_MONITORING':
      return 'Enhanced monitoring';
    case 'MONITOR':
      return 'Monitor';
    case 'CLEAR':
      return 'Clear';
    default: {
      const words = String(band).toLowerCase().replace(/_/g, ' ');
      return words.charAt(0).toUpperCase() + words.slice(1);
    }
  }
}

export function formatFeatureLabel(feature: string): string {
  const words = feature.replace(/_/g, ' ').trim();
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export function formatTypologyLabel(typology: string): string {
  const lower = typology.toLowerCase().replace(/_/g, ' ').trim();
  return lower
    .split(' ')
    .map((w) => (w ? w.charAt(0).toUpperCase() + w.slice(1) : ''))
    .join(' ');
}

export function formatRoleLabel(role: string): string {
  const map: Record<string, string> = {
    VICTIM: 'Victim / Origin',
    SOURCE: 'Origin / Source',
    MULE_L1: 'Mule L1',
    MULE_L2: 'Mule L2',
    RELAY: 'Relay Mule',
    MIXED: 'Multi-role',
    LAYER1_MULE: 'Mule L1',
    LAYER2_SMURF: 'Mule L2',
    SLEEPER_HUB: 'Sleeper hub',
    CYCLE_ORIGIN: 'Cycle origin',
    CONSOLIDATOR: 'Consolidator',
    CASHOUT: 'Cash-out',
    SINK: 'Sink / Cash-out',
  };
  return map[role.toUpperCase()] ?? formatTypologyLabel(role);
}
