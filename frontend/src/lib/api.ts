import type {
  AlertsResponse,
  ExportResponse,
  RingDetail,
  SimulateResponse,
  SimulateStatusResponse,
} from '../types';

const configuredApiBase = (import.meta.env.VITE_API_URL as string | undefined)
  ?.trim()
  .replace(/\/$/, '');

const API_BASE =
  configuredApiBase !== undefined && configuredApiBase !== ''
    ? configuredApiBase
    : import.meta.env.DEV
      ? '/api'
      : '';

async function requestJSON<T>(path: string, init?: RequestInit): Promise<T> {
  const url = `${API_BASE}${path}`;
  const response = await fetch(url, {
    ...init,
    headers: {
      Accept: 'application/json',
      ...(init?.headers ?? {}),
    },
  });
  if (!response.ok) {
    let detail = `HTTP ${response.status}`;
    try {
      const errBody = await response.json();
      if (errBody && typeof errBody.detail === 'string') {
        detail = errBody.detail;
      }
    } catch {
      // ignore json parse errors on error bodies
    }
    throw new Error(detail);
  }
  return (await response.json()) as T;
}

export async function fetchAlerts(): Promise<AlertsResponse> {
  const raw = await requestJSON<AlertsResponse | AlertsResponse['alerts']>('/alerts');
  if (Array.isArray(raw)) {
    return {
      data_source: 'mock',
      generated_at_iso: new Date().toISOString(),
      total_rings: raw.length,
      alerts: raw,
    };
  }
  return raw;
}

export async function fetchRingDetail(
  ringId: string,
  siloBank?: string | null,
): Promise<RingDetail> {
  const query = siloBank ? `?silo_bank=${encodeURIComponent(siloBank)}` : '';
  return requestJSON<RingDetail>(`/ring/${encodeURIComponent(ringId)}${query}`);
}

export async function fetchExportEvidence(ringId: string): Promise<ExportResponse> {
  return requestJSON<ExportResponse>(`/export/${encodeURIComponent(ringId)}`);
}

export async function fetchSimulationStatus(): Promise<SimulateStatusResponse> {
  return requestJSON<SimulateStatusResponse>('/simulate/status');
}

export async function triggerSimulation(seed: number): Promise<SimulateResponse> {
  return requestJSON<SimulateResponse>(`/simulate?seed=${encodeURIComponent(String(seed))}`, {
    method: 'POST',
  });
}
