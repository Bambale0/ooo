"use client";

import type { ReactNode } from "react";
import { motion, useReducedMotion } from "framer-motion";

export default function RevealText({ children, className = "", delay = 0 }: {
  children: ReactNode; className?: string; delay?: number;
}) {
  const reduced = useReducedMotion();
  return <div className="overflow-hidden pb-2">
    <motion.h1 className={className} initial={reduced ? false : { y: "100%" }}
      animate={{ y: 0 }} transition={reduced ? { duration: 0 } : {
        duration: 1, delay, ease: [0.16, 1, 0.3, 1],
      }}>{children}</motion.h1>
  </div>;
}
