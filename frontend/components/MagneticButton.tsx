"use client";

import type { MouseEvent } from "react";
import { motion, useMotionValue, useSpring, useReducedMotion, type HTMLMotionProps } from "framer-motion";

interface Props extends HTMLMotionProps<"button"> {
  strength?: number;
  wrapperClassName?: string;
}

export default function MagneticButton({
  children, className = "", wrapperClassName = "", strength = 0.2,
  disabled = false, type = "button", style, ...props
}: Props) {
  const reduced = useReducedMotion();
  const rawX = useMotionValue(0), rawY = useMotionValue(0);
  const spring = { stiffness: 300, damping: 20, mass: 0.5 };
  const x = useSpring(rawX, spring), y = useSpring(rawY, spring);
  const reset = () => { rawX.set(0); rawY.set(0); };
  const move = (event: MouseEvent<HTMLSpanElement>) => {
    if (disabled || reduced || !window.matchMedia("(hover:hover) and (pointer:fine)").matches) {
      reset(); return;
    }
    const b = event.currentTarget.getBoundingClientRect();
    rawX.set(Math.max(-18, Math.min(18, (event.clientX - b.left - b.width / 2) * strength)));
    rawY.set(Math.max(-10, Math.min(10, (event.clientY - b.top - b.height / 2) * strength)));
  };
  return <span className={"inline-flex max-w-full " + wrapperClassName}
    onMouseMove={move} onMouseLeave={reset} onBlur={reset}>
    <motion.button {...props} type={type} disabled={disabled}
      className={"relative inline-flex min-h-11 max-w-full items-center justify-center gap-2 font-medium " + className}
      style={{ ...style, x: reduced ? 0 : x, y: reduced ? 0 : y }}
      whileHover={disabled || reduced ? undefined : { scale: 1.035 }}
      whileTap={disabled || reduced ? undefined : { scale: 0.97 }}
      transition={{ type: "spring", stiffness: 300, damping: 20 }}>{children}</motion.button>
  </span>;
}
