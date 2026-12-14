"use client";

import { useEffect, useRef, type ReactNode } from "react";
import styles from "../workstation/CopilotConversation.module.css";

export function CopilotSpark({ size = 18 }: { size?: number }) {
  return (
    <svg
      aria-hidden
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.75"
    >
      <circle cx="12" cy="12" r="8.25" />
      <path d="M12 1v6m0 10v6M1 12h6m10 0h6" strokeLinecap="round" />
      <circle cx="12" cy="12" r="2.25" fill="currentColor" stroke="none" />
    </svg>
  );
}

export function PulseOrb({ busy, extreme }: { busy: boolean; extreme?: boolean }) {
  return (
    <span aria-hidden className={styles.orb} data-busy={busy} data-extreme={extreme}>
      <CopilotSpark size={21} />
    </span>
  );
}

export function PhasePulse({ children }: { children: ReactNode }) {
  return <div className={styles.phase} role="status">{children}</div>;
}

export function useComposerInput(value: string, visible: boolean) {
  const input = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    const field = input.current;
    if (!field || !visible) return;
    const resize = () => {
      field.style.height = "auto";
      field.style.height = Math.min(120, field.scrollHeight) + "px";
    };
    resize();
    let width = field.clientWidth;
    const observer = new ResizeObserver(() => {
      if (width === field.clientWidth) return;
      width = field.clientWidth;
      resize();
    });
    observer.observe(field);
    return () => observer.disconnect();
  }, [value, visible]);
  return input;
}
