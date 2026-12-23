import { useCallback, useEffect, useState } from 'react';
import type { AlertItem, RingDetail, SimulateResponse, ThemeMode } from './types';
import { fetchAlerts, fetchRingDetail, fetchSimulationStatus } from './lib/api';
import { useViewportProfile } from './lib/useViewportProfile';
import { TelemetryHeader } from './components/TelemetryHeader';
import { TriageQueue } from './components/TriageQueue';
import { CaseView } from './components/CaseView';

const THEME_STORAGE_KEY = 'ft04_theme';

function readInitialTheme(): ThemeMode {
  if (typeof document !== 'undefined') {
    const attr = document.documentElement.getAttribute('data-theme');
    if (attr === 'dark' || attr === 'light') return attr;
  }
  if (typeof window !== 'undefined') {
    try {
      const stored = window.localStorage.getItem(THEME_STORAGE_KEY);
      if (stored === 'dark' || stored === 'light') return stored;
    } catch {
      // ignore storage access errors
    }
    if (window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches) {
      return 'dark';
    }
  }
  return 'light';
}

export default function App() {
  const viewport = useViewportProfile();

  const [theme, setTheme] = useState<ThemeMode>(readInitialTheme);
  const [dataSource, setDataSource] = useState<'live' | 'mock'>('live');
  const [lastSyncIso, setLastSyncIso] = useState<string | null>(null);
  const [currentSeed, setCurrentSeed] = useState<number>(42);
  const [refreshNonce, setRefreshNonce] = useState<number>(0);
  const [alerts, setAlerts] = useState<AlertItem[]>([]);
  const [alertsLoading, setAlertsLoading] = useState(true);
  const [alertsError, setAlertsError] = useState<string | null>(null);

  const [activeRingId, setActiveRingId] = useState<string | null>(null);
  const [siloBank, setSiloBank] = useState<string | null>(null);
  const [ringDetail, setRingDetail] = useState<RingDetail | null>(null);
  const [ringLoading, setRingLoading] = useState(false);
  const [ringError, setRingError] = useState<string | null>(null);

  useEffect(() => {
    const root = document.documentElement;
    root.setAttribute('data-theme', theme);
    if (theme === 'dark') {
      root.classList.add('dark');
    } else {
      root.classList.remove('dark');
    }
    try {
      window.localStorage.setItem(THEME_STORAGE_KEY, theme);
    } catch {
      // ignore storage quota errors
    }
  }, [theme]);

  const loadAlerts = useCallback(async () => {
    setAlertsLoading(true);
    setAlertsError(null);
    try {
      const res = await fetchAlerts();
      setAlerts(res.alerts);
      setDataSource(res.data_source);
      setLastSyncIso(res.generated_at_iso || null);
    } catch (err) {
      setAlertsError(err instanceof Error ? err.message : 'Unable to reach API');
    } finally {
      setAlertsLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadAlerts();
    fetchSimulationStatus()
      .then((status) => {
        if (typeof status.seed === 'number') setCurrentSeed(status.seed);
      })
      .catch(() => {
        // ignore if status endpoint unavailable
      });
  }, [loadAlerts]);

  useEffect(() => {
    if (!activeRingId) {
      setRingDetail(null);
      return;
    }

    let cancelled = false;
    setRingLoading(true);
    setRingError(null);

    fetchRingDetail(activeRingId, siloBank)
      .then((detail) => {
        if (cancelled) return;
        setRingDetail(detail);
        setDataSource(detail.data_source);
      })
      .catch((err) => {
        if (cancelled) return;
        setRingError(err instanceof Error ? err.message : 'Failed to load ring detail');
      })
      .finally(() => {
        if (!cancelled) setRingLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [activeRingId, siloBank, refreshNonce]);

  const handleSimulationComplete = useCallback(
    async (result: SimulateResponse) => {
      setCurrentSeed(result.seed);
      setDataSource(result.data_source);
      setLastSyncIso(result.generated_at_iso);
      setAlertsLoading(true);
      setAlertsError(null);
      try {
        const res = await fetchAlerts();
        setAlerts(res.alerts);
        setDataSource(res.data_source);
        setLastSyncIso(res.generated_at_iso || result.generated_at_iso);
        if (activeRingId) {
          const stillExists = res.alerts.some((a) => a.ring_id === activeRingId);
          if (stillExists) {
            setSiloBank(null);
            setRefreshNonce((n) => n + 1);
          } else {
            setActiveRingId(null);
            setSiloBank(null);
            setRingDetail(null);
          }
        }
      } catch (err) {
        setAlertsError(err instanceof Error ? err.message : 'Unable to reach API');
      } finally {
        setAlertsLoading(false);
      }
    },
    [activeRingId],
  );

  const handleOpenRing = useCallback((ringId: string) => {
    setSiloBank(null);
    setActiveRingId(ringId);
    window.scrollTo({ top: 0, behavior: 'smooth' });
  }, []);

  const handleBackToTriage = useCallback(() => {
    setActiveRingId(null);
    setSiloBank(null);
    window.scrollTo({ top: 0, behavior: 'smooth' });
  }, []);

  return (
    <div className="min-h-screen bg-[var(--bg-canvas)] text-[var(--text-primary)]">
      <TelemetryHeader
        theme={theme}
        onToggleTheme={() => setTheme((prev) => (prev === 'dark' ? 'light' : 'dark'))}
        dataSource={dataSource}
        lastSyncIso={lastSyncIso}
        currentSeed={currentSeed}
        onSimulationComplete={(res) => void handleSimulationComplete(res)}
        activeRingId={activeRingId}
        activeTypology={ringDetail?.typology ?? null}
        onNavigateHome={handleBackToTriage}
      />

      {activeRingId === null ? (
        <TriageQueue
          alerts={alerts}
          loading={alertsLoading}
          error={alertsError}
          onSelectRing={handleOpenRing}
          onRefresh={() => void loadAlerts()}
        />
      ) : (
        <CaseView
          ring={ringDetail}
          loading={ringLoading}
          error={ringError}
          siloBank={siloBank}
          onSelectSiloBank={setSiloBank}
          onBack={handleBackToTriage}
          theme={theme}
          viewport={viewport}
        />
      )}
    </div>
  );
}
