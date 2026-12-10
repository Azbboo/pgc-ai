"use client";

import { useEffect, useRef, useState, type MouseEvent, type ReactNode } from "react";
import {
  motion,
  useInView,
  useMotionTemplate,
  useMotionValue,
  useReducedMotion,
  useScroll,
  useSpring,
} from "motion/react";

/** Top 2px precision scroll-progress beam hugging the sticky navbar. */
export function ScrollProgressBeam() {
  const { scrollYProgress } = useScroll();
  const scaleX = useSpring(scrollYProgress, {
    stiffness: 180,
    damping: 28,
    restDelta: 0.001,
  });

  return (
    <motion.div
      aria-hidden="true"
      style={{ scaleX, transformOrigin: "0% 50%" }}
      className="pointer-events-none fixed inset-x-0 top-0 z-50 h-[2px] bg-gradient-to-r from-up via-gold to-optic"
    />
  );
}

export interface SpotlightCardProps {
  children: ReactNode;
  className?: string;
  spotlightTone?: "optic" | "up" | "gold" | "mood";
}

const TONE_RGB_VAR: Record<NonNullable<SpotlightCardProps["spotlightTone"]>, string> = {
  optic: "var(--optic-rgb)",
  up: "var(--up-rgb)",
  gold: "var(--gold-rgb)",
  mood: "var(--mood-rgb)",
};

/** 60fps cursor-tracking spotlight card with zero React re-renders on pointer move. */
export function SpotlightCard({
  children,
  className = "",
  spotlightTone = "optic",
}: SpotlightCardProps) {
  const reduced = useReducedMotion();
  const mouseX = useMotionValue(-320);
  const mouseY = useMotionValue(-320);
  const rgbVar = TONE_RGB_VAR[spotlightTone];

  const glowBg = useMotionTemplate`radial-gradient(280px circle at ${mouseX}px ${mouseY}px, rgb(${rgbVar} / 0.14), transparent 72%)`;

  const handleMove = (e: MouseEvent<HTMLDivElement>) => {
    if (reduced) return;
    const rect = e.currentTarget.getBoundingClientRect();
    mouseX.set(e.clientX - rect.left);
    mouseY.set(e.clientY - rect.top);
  };

  const handleLeave = () => {
    mouseX.set(-320);
    mouseY.set(-320);
  };

  return (
    <div
      onMouseMove={handleMove}
      onMouseLeave={handleLeave}
      className={`panel-card group relative overflow-hidden ${className}`.trim()}
    >
      {!reduced && (
        <motion.div
          aria-hidden="true"
          style={{ background: glowBg }}
          className="pointer-events-none absolute inset-0 opacity-0 transition-opacity duration-300 group-hover:opacity-100"
        />
      )}
      <div className="relative z-10 h-full">{children}</div>
    </div>
  );
}

/** Smooth spring viewport reveal honoring prefers-reduced-motion. */
export function RevealBlock({
  children,
  delay = 0,
  className = "",
}: {
  children: ReactNode;
  delay?: number;
  className?: string;
}) {
  const reduced = useReducedMotion();

  if (reduced) {
    return <div className={className}>{children}</div>;
  }

  return (
    <motion.div
      initial={{ opacity: 0, y: 18 }}
      whileInView={{ opacity: 1, y: 0 }}
      viewport={{ once: true, amount: 0.18 }}
      transition={{
        type: "spring",
        stiffness: 170,
        damping: 22,
        delay,
      }}
      className={className}
    >
      {children}
    </motion.div>
  );
}

/** Animated count-up numeric headline value that triggers once when scrolled into view. */
export function AnimatedMetricValue({
  target,
  suffix = "",
  formatter,
}: {
  target: number;
  suffix?: string;
  formatter?: (n: number) => string;
}) {
  const reduced = useReducedMotion();
  const ref = useRef<HTMLSpanElement | null>(null);
  const inView = useInView(ref, { once: true, amount: 0.4 });
  const [display, setDisplay] = useState(target);

  useEffect(() => {
    if (!inView || reduced) {
      setDisplay(target);
      return;
    }
    const durationMs = 780;
    const start = performance.now();
    let rafId = 0;

    const tick = (now: number) => {
      const elapsed = now - start;
      const progress = Math.min(1, elapsed / durationMs);
      // Cubic ease-out
      const eased = 1 - Math.pow(1 - progress, 3);
      setDisplay(Math.round(target * eased));
      if (progress < 1) {
        rafId = window.requestAnimationFrame(tick);
      }
    };

    setDisplay(0);
    rafId = window.requestAnimationFrame(tick);
    return () => window.cancelAnimationFrame(rafId);
  }, [inView, target, reduced]);

  const text = formatter ? formatter(display) : String(display);
  return (
    <span ref={ref}>
      {text}
      {suffix}
    </span>
  );
}
