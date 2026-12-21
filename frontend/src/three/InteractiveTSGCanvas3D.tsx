import { useState } from 'react';
import { Canvas } from '@react-three/fiber';
import { RotateCcw } from 'lucide-react';
import type { RingDetail, ThemeMode } from '../types';
import type { ViewportProfile } from '../lib/useViewportProfile';
import { AxonometricTSGScene } from './AxonometricTSGScene';
import { WebGLErrorBoundary } from './WebGLErrorBoundary';

export interface InteractiveTSGCanvas3DProps {
  ring: RingDetail;
  theme: ThemeMode;
  selectedAccountId: string | null;
  selectedEdgeId: string | null;
  onSelectAccount: (accountId: string) => void;
  onSelectEdge: (txId: string) => void;
  viewport: ViewportProfile;
}

export function InteractiveTSGCanvas3D({
  ring,
  theme,
  selectedAccountId,
  selectedEdgeId,
  onSelectAccount,
  onSelectEdge,
  viewport,
}: InteractiveTSGCanvas3DProps) {
  const [resetKey, setResetKey] = useState(0);

  return (
    <div className="relative h-[440px] w-full overflow-hidden rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] sm:h-[520px]">
      <div className="pointer-events-none absolute left-3 top-3 z-10 flex flex-wrap items-center gap-2">
        <span className="rounded-md border border-[var(--border-ui)] bg-[var(--bg-surface)] px-2.5 py-1 text-xs font-medium text-[var(--text-secondary)]">
          Left → Right: First-seen order
        </span>
        {ring.silo_context.active && (
          <span className="rounded-md border border-[var(--danger-border)] bg-[var(--danger-bg)] px-2.5 py-1 text-xs font-medium text-[var(--danger)]">
            Silo: {ring.silo_context.silo_bank?.replace('BANK_', 'Bank ')} isolated
          </span>
        )}
      </div>

      <button
        type="button"
        onClick={() => setResetKey((k) => k + 1)}
        className="btn-secondary absolute right-3 top-3 z-10 h-8 px-2.5 text-xs"
        aria-label="Reset 3D camera view"
      >
        <RotateCcw className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
        <span>Reset view</span>
      </button>

      <div className="pointer-events-none absolute bottom-3 left-3 z-10 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2.5 py-1 text-xs text-[var(--text-muted)]">
        Drag to orbit · Scroll to zoom · Click nodes or links to inspect
      </div>

      <WebGLErrorBoundary>
        <Canvas
          key={resetKey}
          dpr={viewport.dpr}
          camera={{ position: [0.4, 6.2, 10.6], fov: 36, near: 0.1, far: 80 }}
          gl={{ antialias: true, powerPreference: 'high-performance', alpha: false }}
          onCreated={({ gl }) => {
            gl.domElement.addEventListener('webglcontextlost', (e) => {
              e.preventDefault();
            });
          }}
        >
          <AxonometricTSGScene
            ring={ring}
            theme={theme}
            selectedAccountId={selectedAccountId}
            selectedEdgeId={selectedEdgeId}
            onSelectAccount={onSelectAccount}
            onSelectEdge={onSelectEdge}
            tubeRadialSegments={viewport.tubeRadialSegments}
            reducedMotion={viewport.reducedMotion}
          />
        </Canvas>
      </WebGLErrorBoundary>
    </div>
  );
}
