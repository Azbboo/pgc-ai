"use client";

import { useEffect, useRef, type MouseEvent, type ReactNode } from "react";
import { m, useMotionValue, useScroll, useSpring } from "motion/react";
import { PrecisionNumber } from "@/components/ui/PrecisionNumber";
import { MOTION_TRANSITIONS } from "@/lib/motionPresets";
import { useFinePointer, useMotionGuard } from "@/lib/useMotionGuard";

/** Top 2px precision scroll-progress beam hugging the sticky navbar. */
export function ScrollProgressBeam() {
  const { scrollYProgress } = useScroll();
  const scaleX = useSpring(scrollYProgress, {
    stiffness: MOTION_TRANSITIONS.showcaseSpring.stiffness,
    damping: MOTION_TRANSITIONS.showcaseSpring.damping,
    mass: MOTION_TRANSITIONS.showcaseSpring.mass,
    restDelta: 0.001,
  });

  return (
    <m.div
      aria-hidden="true"
      style={{ scaleX, transformOrigin: "0% 50%" }}
      className="pointer-events-none fixed inset-x-0 top-0 z-50 h-[2px] bg-optic motion-reduce:hidden"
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

/** 60fps fine-pointer spotlight card using GPU transform on a pre-painted glow layer (zero React re-renders). */
export function SpotlightCard({
  children,
  className = "",
  spotlightTone = "optic",
}: SpotlightCardProps) {
  const { motionPaused } = useMotionGuard();
  const finePointer = useFinePointer();
  const x = useMotionValue(-320);
  const y = useMotionValue(-320);
  const rgbVar = TONE_RGB_VAR[spotlightTone];
  const interactive = finePointer && !motionPaused;

  const handleMove = (e: MouseEvent<HTMLDivElement>) => {
    if (!interactive) return;
    const rect = e.currentTarget.getBoundingClientRect();
    x.set(e.clientX - rect.left);
    y.set(e.clientY - rect.top);
  };

  const handleLeave = () => {
    x.set(-320);
    y.set(-320);
  };

  return (
    <div
      onMouseMove={handleMove}
      onMouseLeave={handleLeave}
      className={`group relative overflow-hidden rounded-md border border-hairline bg-panel ${className}`.trim()}
    >
      <m.div
        aria-hidden="true"
        style={{
          x,
          y,
          background: `radial-gradient(circle, rgb(${rgbVar} / 0.14) 0%, transparent 72%)`,
        }}
        className="pointer-events-none absolute -left-[220px] -top-[220px] h-[440px] w-[440px] rounded-full opacity-0 transition-opacity duration-300 group-hover:opacity-100 motion-reduce:hidden"
      />
      <div className="relative z-10 h-full">{children}</div>
    </div>
  );
}

/**
 * Progressive below-fold reveal:
 * - SSR, first frame, no-JS, anchor direct links, scroll restoration, focus jumps, and reduced-motion stay 100% visible (zero opacity:0).
 * - Only blocks starting completely below the viewport play a single light rise when first scrolled into view, then unobserve.
 */
export function RevealBlock({
  children,
  delay = 0,
  className = "",
}: {
  children: ReactNode;
  delay?: number;
  className?: string;
}) {
  const { hydrated, motionPaused } = useMotionGuard();
  const containerRef = useRef<HTMLDivElement | null>(null);
  const sentinelRef = useRef<HTMLSpanElement | null>(null);
  const playedRef = useRef(false);
  const activeAnimRef = useRef<Animation | null>(null);
  const motionPausedRef = useRef(motionPaused);
  motionPausedRef.current = motionPaused;

  const settleActiveAnim = () => {
    const anim = activeAnimRef.current;
    if (!anim) return;
    activeAnimRef.current = null;
    try {
      anim.finish();
    } catch {
      anim.cancel();
    }
  };

  // Immediately terminate any in-flight reveal WAAPI animation on reduced-motion or theme-switch.
  useEffect(() => {
    if (motionPaused) settleActiveAnim();
  }, [motionPaused]);

  // Immediately settle any in-flight animation on focusin or unmount so keyboard targets are immediately readable.
  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;
    const handleFocusIn = () => {
      playedRef.current = true;
      settleActiveAnim();
    };
    container.addEventListener("focusin", handleFocusIn);
    return () => {
      container.removeEventListener("focusin", handleFocusIn);
      settleActiveAnim();
    };
  }, []);

  useEffect(() => {
    if (!hydrated || motionPaused || playedRef.current) return;
    const container = containerRef.current;
    const sentinel = sentinelRef.current;
    if (!container || !sentinel || typeof IntersectionObserver === "undefined") return;

    // Already visible, above fold, anchor-jumped, or scroll-restored -> stay immediately visible without replay.
    const initialTop = sentinel.getBoundingClientRect().top;
    if (initialTop < window.innerHeight) {
      playedRef.current = true;
      return;
    }

    const cancelObserverOnFocus = () => {
      playedRef.current = true;
      observer.disconnect();
      settleActiveAnim();
    };
    container.addEventListener("focusin", cancelObserverOnFocus, { once: true });

    const observer = new IntersectionObserver(
      (entries) => {
        const hit = entries.some((entry) => entry.isIntersecting);
        if (!hit || playedRef.current || motionPausedRef.current) return;
        playedRef.current = true;
        observer.unobserve(sentinel);
        observer.disconnect();
        if (typeof container.animate === "function") {
          const anim = container.animate(
            [
              { opacity: 0.25, transform: "translateY(14px)" },
              { opacity: 1, transform: "translateY(0)" },
            ],
            {
              duration: Math.round(MOTION_TRANSITIONS.showcaseReveal.duration * 1000),
              delay: Math.round(delay * 1000),
              easing: "cubic-bezier(0.22, 1, 0.36, 1)",
              fill: "backwards",
            }
          );
          activeAnimRef.current = anim;
          const clearRef = () => {
            if (activeAnimRef.current === anim) activeAnimRef.current = null;
          };
          anim.addEventListener?.("finish", clearRef, { once: true });
          anim.addEventListener?.("cancel", clearRef, { once: true });
        }
      },
      { threshold: 0.01 }
    );

    observer.observe(sentinel);
    return () => {
      container.removeEventListener("focusin", cancelObserverOnFocus);
      observer.disconnect();
    };
  }, [hydrated, motionPaused, delay]);

  return (
    <m.div ref={containerRef} initial={false} className={className ? `relative ${className}` : "relative"}>
      <span ref={sentinelRef} aria-hidden="true" className="pointer-events-none absolute left-0 top-0 h-px w-px" />
      {children}
    </m.div>
  );
}

/** Showroom numeric headline value unified on PrecisionNumber (zero 780ms RAF loop). */
export function AnimatedMetricValue({
  target,
  suffix = "",
  formatter,
}: {
  target: number;
  suffix?: string;
  formatter?: (n: number) => string;
}) {
  return (
    <span>
      <PrecisionNumber
        value={target}
        mode="integer"
        useGrouping={Boolean(formatter)}
        formatter={formatter}
        suffix={suffix}
        contextKey={`about-metric-${target}-${suffix}`}
      />
    </span>
  );
}
