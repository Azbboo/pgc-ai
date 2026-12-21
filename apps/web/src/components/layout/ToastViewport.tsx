"use client";

import { useEffect, useRef, useState } from "react";
import { AlertTriangle, CheckCircle2, Info, ShieldX, X } from "lucide-react";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { ToastNotice } from "@/types/terminal";

const TOAST_DURATION_MS = 4200;

function ToastItemCard({ toast, onDismiss }: { toast: ToastNotice; onDismiss: (id: string) => void }) {
  const [hovered, setHovered] = useState(false);
  const [focused, setFocused] = useState(false);
  const paused = hovered || focused;
  const compact = toast.tone === "success" && !toast.description;
  const remainingRef = useRef(compact ? 2300 : TOAST_DURATION_MS);
  const startedAtRef = useRef(Date.now());

  useEffect(() => {
    if (paused) {
      remainingRef.current = Math.max(400, remainingRef.current - (Date.now() - startedAtRef.current));
      return;
    }
    startedAtRef.current = Date.now();
    const timer = window.setTimeout(() => {
      onDismiss(toast.id);
    }, remainingRef.current);
    return () => window.clearTimeout(timer);
  }, [paused, onDismiss, toast.id]);

  const toneConfig =
    toast.tone === "danger"
      ? {
          border: "border-statusDanger/45",
          iconBg: "bg-statusDanger/15 text-statusDanger",
          bar: "bg-statusDanger",
          Icon: ShieldX,
        }
      : toast.tone === "warn"
        ? {
            border: "border-gold/45",
            iconBg: "bg-gold/15 text-gold",
            bar: "bg-gold",
            Icon: AlertTriangle,
          }
        : toast.tone === "success"
          ? {
              border: "border-statusSuccess/45",
              iconBg: "bg-statusSuccess/15 text-statusSuccess",
              bar: "bg-statusSuccess",
              Icon: CheckCircle2,
            }
          : {
              border: "border-optic/45",
              iconBg: "bg-optic/15 text-optic",
              bar: "bg-optic",
              Icon: Info,
            };

  const { Icon } = toneConfig;
  if (compact)
    return (
      <div
        role="status"
        className="pgc-toast-item glass-surface pointer-events-none inline-flex max-w-full items-center gap-2 self-end rounded-full max-md:self-center px-3 py-2 text-xs leading-5 text-ink1 shadow-lg"
      >
        <Icon aria-hidden size={15} className="shrink-0 text-statusSuccess" />
        <span className="break-words">{toast.title}</span>
      </div>
    );

  return (
    <div
      role={toast.tone === "danger" ? "alert" : "status"}
      onPointerEnter={(event) => {
        if (event.pointerType === "mouse") setHovered(true);
      }}
      onPointerLeave={() => setHovered(false)}
      onFocus={() => setFocused(true)}
      onBlur={() => setFocused(false)}
      data-paused={paused}
      className={`pgc-toast-item glass-surface pointer-events-auto relative overflow-hidden rounded-card shadow-lg border ${toneConfig.border}`}
    >
      <div className="flex items-start gap-2.5 px-3 py-2.5">
        <span
          className={`mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-md ${toneConfig.iconBg}`}
        >
          <Icon className="h-3.5 w-3.5" />
        </span>
        <div className="min-w-0 flex-1">
          <div className="text-xs font-semibold leading-snug text-ink1">{toast.title}</div>
          {toast.description && (
            <p className="mt-0.5 text-[11px] leading-relaxed text-ink2">{toast.description}</p>
          )}
        </div>
        <button
          type="button"
          onClick={() => onDismiss(toast.id)}
          aria-label="关闭提示"
          className="-mr-1.5 -mt-1.5 grid size-8 place-items-center rounded-full text-ink2 transition-colors hover:bg-subtle hover:text-ink1"
        >
          <X className="h-3.5 w-3.5" />
        </button>
      </div>
      {/* Hover-pausable bottom countdown hairline */}
      <div className="h-[2px] w-full bg-hairline/50">
        <div className={`pgc-toast-progress h-full w-full ${toneConfig.bar}`} />
      </div>
    </div>
  );
}

export function ToastViewport() {
  const toasts = useTerminalStore((s) => s.toasts);
  const dismissToast = useTerminalStore((s) => s.dismissToast);

  if (toasts.length === 0) return null;

  return (
    <div className="pointer-events-none fixed z-50 flex w-80 max-w-[calc(100vw-2rem)] flex-col gap-2 max-md:left-1/2 max-md:-translate-x-1/2 max-md:top-[max(env(safe-area-inset-top),8px)] md:bottom-12 md:right-4">
      {toasts.map((t) => (
        <ToastItemCard key={t.id} toast={t} onDismiss={dismissToast} />
      ))}
    </div>
  );
}
