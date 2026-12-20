import { useEffect, useState } from 'react';

export interface ViewportProfile {
  width: number;
  isMobile: boolean;
  isTablet: boolean;
  isDesktop: boolean;
  isTouch: boolean;
  reducedMotion: boolean;
  dpr: [number, number];
  tubeRadialSegments: number;
  allowGlassShader: boolean;
}

function readProfile(): ViewportProfile {
  if (typeof window === 'undefined') {
    return {
      width: 1440,
      isMobile: false,
      isTablet: false,
      isDesktop: true,
      isTouch: false,
      reducedMotion: false,
      dpr: [1, 2],
      tubeRadialSegments: 14,
      allowGlassShader: true,
    };
  }
  const width = window.innerWidth;
  const isMobile = width < 768;
  const isTablet = width >= 768 && width < 1024;
  const isDesktop = width >= 1024;
  const isTouch =
    'ontouchstart' in window || (navigator.maxTouchPoints ?? 0) > 0;
  const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  return {
    width,
    isMobile,
    isTablet,
    isDesktop,
    isTouch,
    reducedMotion,
    dpr: isMobile ? [1, 1.25] : [1, 2],
    tubeRadialSegments: isMobile ? 8 : 14,
    allowGlassShader: !isMobile && !reducedMotion,
  };
}

export function useViewportProfile(): ViewportProfile {
  const [profile, setProfile] = useState<ViewportProfile>(() => readProfile());

  useEffect(() => {
    const onResize = () => setProfile(readProfile());
    const media = window.matchMedia('(prefers-reduced-motion: reduce)');
    window.addEventListener('resize', onResize, { passive: true });
    media.addEventListener('change', onResize);
    return () => {
      window.removeEventListener('resize', onResize);
      media.removeEventListener('change', onResize);
    };
  }, []);

  return profile;
}
