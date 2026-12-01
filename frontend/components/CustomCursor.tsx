"use client";

import { useEffect, useRef, useState } from "react";
import { motion, useMotionValue, useSpring, useReducedMotion } from "framer-motion";

export default function CustomCursor() {
  const reduced = useReducedMotion();
  const [visible, setVisible] = useState(false);
  const [hovered, setHovered] = useState(false);
  const active = useRef(false);
  const rawX = useMotionValue(-100);
  const rawY = useMotionValue(-100);
  const spring = { stiffness: 300, damping: 20, mass: 0.5 };
  const x = useSpring(rawX, spring);
  const y = useSpring(rawY, spring);

  useEffect(() => {
    const media = window.matchMedia("(hover: hover) and (pointer: fine)");
    const root = document.documentElement;
    const hide = () => {
      active.current = false;
      setVisible(false);
      setHovered(false);
      delete root.dataset.cultCursor;
    };
    if (reduced) { hide(); return; }
    const move = (event: PointerEvent) => {
      const target = event.target;
      if (!media.matches || event.pointerType !== "mouse" || !(target instanceof Element)
          || target.closest("input,textarea,select,[contenteditable=true],[data-native-cursor]")) {
        hide(); return;
      }
      const nextX = event.clientX - 16, nextY = event.clientY - 16;
      rawX.set(nextX); rawY.set(nextY);
      if (!active.current) {
        x.jump(nextX); y.jump(nextY);
        active.current = true; setVisible(true);
        root.dataset.cultCursor = "active";
      }
      setHovered(Boolean(target.closest("a[href],button:not(:disabled)")));
    };
    const leave = (event: PointerEvent) => { if (!event.relatedTarget) hide(); };
    const key = (event: KeyboardEvent) => { if (event.key === "Tab") hide(); };
    const visibility = () => { if (document.hidden) hide(); };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerout", leave);
    window.addEventListener("blur", hide);
    window.addEventListener("keydown", key);
    document.addEventListener("visibilitychange", visibility);
    media.addEventListener("change", hide);
    return () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerout", leave);
      window.removeEventListener("blur", hide);
      window.removeEventListener("keydown", key);
      document.removeEventListener("visibilitychange", visibility);
      media.removeEventListener("change", hide);
      delete root.dataset.cultCursor;
      active.current = false;
    };
  }, [rawX, rawY, x, y, reduced]);

  return <motion.div aria-hidden="true"
    className="cult-cursor pointer-events-none fixed left-0 top-0 z-[100] h-8 w-8 rounded-full bg-white mix-blend-difference"
    initial={false} style={{ x, y }}
    animate={{ opacity: visible ? 1 : 0, scale: hovered ? 2.5 : 1 }}
    transition={{ type: "spring", stiffness: 300, damping: 20 }} />;
}
