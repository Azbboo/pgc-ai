/**
 * Shared Swiss-precision motion presets with explicit unit separation:
 * - Motion transitions use seconds (`MOTION_TRANSITIONS`)
 * - CSS keyframes/transitions use milliseconds (`CSS_DURATION_MS`)
 * - NumberFlow timings use milliseconds (`NUMBER_FLOW_TIMINGS`)
 */

export const SWISS_EASE = [0.22, 1, 0.36, 1] as const;
export const EXIT_EASE = [0.4, 0, 1, 1] as const;

/** CSS overlay and micro-interaction durations in milliseconds. */
export const CSS_DURATION_MS = {
  railSlide: 145,
  dialogIn: 145,
  dialogOut: 125,
  backdropIn: 135,
  backdropOut: 120,
  drawerIn: 155,
  drawerOut: 135,
  popoverIn: 135,
  popoverOut: 120,
  tooltipIn: 125,
  tooltipOut: 120,
  barGrow: 160,
  quickFillAck: 260,
} as const;

/** Motion (`motion/react`) transitions in seconds. */
export const MOTION_TRANSITIONS = {
  /** Critically damped 145ms glide for desk tab/nav rails, zero overshoot. */
  rail: {
    type: "tween" as const,
    duration: 0.145,
    ease: SWISS_EASE,
  },
  /** Zero-duration snap when reduced-motion or theme switching is active. */
  instant: {
    duration: 0,
  },
  /** Crisp 160ms collapse for dismissed agent pick rows. */
  rowCollapse: {
    type: "tween" as const,
    duration: 0.16,
    ease: SWISS_EASE,
  },
  /** Gentle 150ms entrance for newly appended copilot turns. */
  messageEnter: {
    type: "tween" as const,
    duration: 0.15,
    ease: SWISS_EASE,
  },
  /** Soft showroom spring for public `/about`, `/login`, `/register` surfaces. */
  showcaseSpring: {
    type: "spring" as const,
    stiffness: 190,
    damping: 26,
    mass: 0.9,
  },
  /** Single-shot section reveal on marketing showcase. */
  showcaseReveal: {
    type: "tween" as const,
    duration: 0.26,
    ease: SWISS_EASE,
  },
} as const;

/** NumberFlow (`@number-flow/react`) WAAPI timings in milliseconds (160–240ms). */
export const NUMBER_FLOW_TIMINGS = {
  transformTiming: {
    duration: 210,
    easing: "cubic-bezier(0.22, 1, 0.36, 1)",
  },
  spinTiming: {
    duration: 220,
    easing: "cubic-bezier(0.22, 1, 0.36, 1)",
  },
  opacityTiming: {
    duration: 165,
    easing: "ease-out",
  },
} as const;
