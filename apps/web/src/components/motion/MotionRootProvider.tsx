"use client";

import { domMax, LazyMotion, MotionConfig } from "motion/react";
import type { ReactNode } from "react";

/**
 * Root motion foundation with zero extra DOM nodes:
 * - Enforces `reducedMotion="user"` globally
 * - Loads `domMax` features in `strict` mode so every component uses lightweight `m.*`
 */
export function MotionRootProvider({ children }: { children: ReactNode }) {
  return (
    <MotionConfig reducedMotion="user">
      <LazyMotion features={domMax} strict>
        {children}
      </LazyMotion>
    </MotionConfig>
  );
}
