import React from 'react';

interface WebGLErrorBoundaryProps {
  children: React.ReactNode;
  fallback?: React.ReactNode;
}

interface WebGLErrorBoundaryState {
  hasError: boolean;
}

export class WebGLErrorBoundary extends React.Component<
  WebGLErrorBoundaryProps,
  WebGLErrorBoundaryState
> {
  constructor(props: WebGLErrorBoundaryProps) {
    super(props);
    this.state = { hasError: false };
  }

  static getDerivedStateFromError(): WebGLErrorBoundaryState {
    return { hasError: true };
  }

  componentDidCatch(): void {
    // Gracefully degrade without crashing the dashboard
  }

  render() {
    if (this.state.hasError) {
      return (
        this.props.fallback ?? (
          <div className="flex h-full w-full items-center justify-center rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-subtle)] p-6 text-center">
            <div>
              <p className="text-sm font-medium text-[var(--text-primary)]">
                3D view unavailable
              </p>
              <p className="mt-1 text-xs text-[var(--text-secondary)]">
                WebGL is disabled on this device. Switch to 2D Swimlanes for full interactive analysis.
              </p>
            </div>
          </div>
        )
      );
    }
    return this.props.children;
  }
}
