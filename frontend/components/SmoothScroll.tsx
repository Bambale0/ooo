"use client";

import { useMemo, type ReactNode } from "react";
import { ReactLenis } from "lenis/react";
import { MotionConfig, useReducedMotion } from "framer-motion";

export default function SmoothScroll({ children }: { children: ReactNode }) {
  const reduced = useReducedMotion();
  const options = useMemo(() => ({
    lerp: 0.05, duration: 1.5, smoothWheel: !reduced,
    syncTouch: false, autoRaf: true, allowNestedScroll: true,
  }), [reduced]);

  return <MotionConfig reducedMotion="user">
    <ReactLenis root options={options}>{children}</ReactLenis>
  </MotionConfig>;
}
