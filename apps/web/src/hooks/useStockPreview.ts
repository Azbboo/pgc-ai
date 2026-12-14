"use client";

import { composing } from "@/lib/composition";
import { useEffect } from "react";
import type { QuickViewQueueItem } from "@/types/terminal";
import { isLocalDay } from "@/lib/decisionSource";
import { previewSymbol } from "@/stores/stockPreview";
import { useTerminalStore } from "@/stores/useTerminalStore";

const rowSelector = "[data-stock-symbol],[data-preview-symbol],[data-us-preview]";
const excluded =
  'input, textarea, select, label, [contenteditable], [role="textbox"], [role="dialog"], [role="menu"], [inert]';

function asOf(row: HTMLElement) {
  return row.closest<HTMLElement>("[data-preview-day]")?.dataset.previewDay;
}
function getSymbol(row: HTMLElement) {
  const us = row.dataset.usPreview != null;
  return previewSymbol(
    row.dataset.usPreview ?? row.dataset.stockSymbol ?? row.dataset.previewSymbol ?? "",
    us ? "US" : "CN_A"
  );
}
function access(row: HTMLElement): QuickViewQueueItem["usAccess"] {
  const tag = row.dataset.stockAccess;
  return tag === "core" || tag === "eod" || tag === "directory" ? tag : undefined;
}
function readTarget(target: EventTarget | null) {
  if (!(target instanceof Element) || target.closest(excluded)) return;
  const row = target.closest<HTMLElement>(rowSelector);
  if (!row || row.matches(':disabled,[aria-disabled="true"]')) return;
  const button = target.closest<HTMLElement>('button, a, [role="button"]');
  if (button && button !== row && !button.hasAttribute("data-preview-target")) return;
  const symbol = getSymbol(row);
  const day = asOf(row);
  const state = useTerminalStore.getState();
  if (
    !symbol ||
    (day != null && !isLocalDay(day)) ||
    state.hideResearch ||
    state.hideSymbols ||
    (state.marketMode === "US") !== (row.dataset.usPreview != null) ||
    state.quickViewSymbol ||
    state.activeView === "replay" ||
    state.stockContextMenu
  )
    return;
  const focus = button ?? row.querySelector<HTMLElement>("[data-preview-target]") ?? row;
  return { row, focus, symbol, day };
}

type Target = NonNullable<ReturnType<typeof readTarget>>;
function reveal({ row, focus, symbol, day }: Target, menu?: { x: number; y: number }) {
  if (!row.isConnected || getSymbol(row) !== symbol || asOf(row) !== day) return;
  const state = useTerminalStore.getState();
  const list = row.closest<HTMLElement>("[data-preview-list],tbody,thead,.desk-scroll") ?? row.parentElement;
  const rows = Array.from(list?.querySelectorAll<HTMLElement>(rowSelector) ?? [row]);
  const queue = {
    title: list?.dataset.previewList || "当前列表",
    day,
    items: rows
      .filter(
        (r) =>
          (r.dataset.usPreview != null) === (row.dataset.usPreview != null) &&
          asOf(r) === day &&
          !r.matches(":disabled") &&
          r.getClientRects().length
      )
      .map((r) => ({
        symbol: getSymbol(r),
        name: r.dataset.stockName,
        tag: r.dataset.stockTag,
        usAccess: access(r),
      })),
  };
  focus.focus({ preventScroll: true });
  if (menu && !day) state.openStockContextMenu({ ...menu, symbol, name: row.dataset.stockName, queue });
  else state.openQuickView(symbol, queue);
}
function stop(event: Event) {
  event.preventDefault();
  event.stopPropagation();
}

/** Delegate at the shell. Pending gestures keep neither a row subscription nor a timer after teardown. */
export function useStockPreview() {
  useEffect(() => {
    let held: { id: number; x: number; y: number; timer: number; target: Target } | null = null;
    let blocked: { id: number; row: HTMLElement; until: number } | null = null;
    const cancel = () => {
      if (held) window.clearTimeout(held.timer);
      held = null;
    };
    const down = (e: PointerEvent) => {
      cancel();
      if (e.isPrimary) blocked = null;
      if (e.pointerType !== "touch" || !e.isPrimary || e.button !== 0) return;
      const target = readTarget(e.target);
      if (!target) return;
      const timer = window.setTimeout(() => {
        const next = readTarget(target.focus);
        cancel();
        if (
          next?.symbol !== target.symbol ||
          next.day !== target.day ||
          document.visibilityState === "hidden"
        )
          return;
        blocked = { id: e.pointerId, row: target.row, until: Infinity };
        reveal(target);
      }, 460);
      held = { id: e.pointerId, x: e.clientX, y: e.clientY, timer, target };
    };
    const move = (e: PointerEvent) => {
      if (held && (e.pointerId !== held.id || Math.hypot(e.clientX - held.x, e.clientY - held.y) > 9))
        cancel();
    };
    const release = (e: PointerEvent) => {
      cancel();
      if (blocked?.id === e.pointerId) blocked.until = performance.now() + 750;
    };
    const suppress = (e: MouseEvent) => {
      if (!blocked || performance.now() > blocked.until) return false;
      return (
        (e.target instanceof Node && blocked.row.contains(e.target)) ||
        ("pointerId" in e && e.pointerId === blocked.id)
      );
    };
    const click = (e: MouseEvent) => {
      if (suppress(e)) {
        stop(e);
        blocked = null;
      }
    };
    const menu = (e: MouseEvent) => {
      if (e.defaultPrevented) return;
      if (suppress(e) || (held && e.target instanceof Node && held.target.row.contains(e.target)))
        return stop(e);
      const target = readTarget(e.target);
      if (!target) return;
      stop(e);
      reveal(target, { x: e.clientX, y: e.clientY });
    };
    const key = (e: KeyboardEvent) => {
      if (e.defaultPrevented || e.metaKey || e.ctrlKey || e.altKey || composing(e) || e.repeat) return;
      const space = e.key === " " && !e.shiftKey;
      if (!space && e.key !== "ContextMenu" && !(e.shiftKey && e.key === "F10")) return;
      const target = readTarget(e.target);
      if (!target) return;
      stop(e);
      const rect = target.focus.getBoundingClientRect();
      reveal(target, space ? undefined : { x: rect.left + 16, y: rect.top + 18 });
    };
    const controller = new AbortController();
    const options = { capture: true, signal: controller.signal };
    document.addEventListener("pointerdown", down, options);
    document.addEventListener("pointermove", move, options);
    document.addEventListener("pointerup", release, options);
    document.addEventListener("pointercancel", release, options);
    document.addEventListener("lostpointercapture", cancel, options);
    document.addEventListener("visibilitychange", cancel, options);
    document.addEventListener("contextmenu", menu, options);
    document.addEventListener("click", click, options);
    document.addEventListener("keydown", key, options);
    window.addEventListener("scroll", cancel, options);
    window.addEventListener("blur", cancel, options);
    return () => {
      cancel();
      controller.abort();
    };
  }, []);
}
