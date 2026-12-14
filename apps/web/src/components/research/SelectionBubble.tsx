"use client";

import { useQueryClient } from "@tanstack/react-query";

import { useEffect, useState } from "react";
import { ScanText } from "lucide-react";
import { onChart, useStudy } from "@/hooks/useStudy";
import { useTerminalStore, useAuthStore } from "@/stores/useTerminalStore";

type Choice = {
  symbols: string[];
  excerpt: string;
  left: number;
  top: number;
  toDay?: string;
  scope: HTMLElement;
};

function read(): Choice | null {
  const sel = window.getSelection();
  if (!sel?.rangeCount || sel.isCollapsed || sel.rangeCount !== 1) return null;
  const text = sel.toString().trim();
  if (!text || text.length < 2) return null;
  const start = sel.anchorNode?.parentElement;
  const end = sel.focusNode?.parentElement;
  const selector = "[data-research-symbols]";
  const scope = start?.closest<HTMLElement>(selector);
  if (!scope?.dataset.researchSymbols || scope !== end?.closest(selector) || !scope.closest("main"))
    return null;
  const skip = "button,input,textarea,select,form,[contenteditable],[data-no-study],[role=dialog]";
  if (
    start?.closest(skip) ||
    end?.closest(skip) ||
    document.activeElement?.matches("input,textarea,[contenteditable]")
  )
    return null;
  const range = sel.getRangeAt(0);
  if (
    Array.from(scope.querySelectorAll(selector + ",[data-no-study],input,textarea")).some((child) =>
      range.intersectsNode(child)
    )
  )
    return null;
  const rect = range.getBoundingClientRect();
  if (
    !rect.height ||
    !rect.width ||
    rect.bottom <= 0 ||
    rect.top >= window.innerHeight ||
    rect.right <= 0 ||
    rect.left >= window.innerWidth
  )
    return null;
  const x = Math.min(window.innerWidth - 1, Math.max(0, rect.left + rect.width / 2));
  const y = (Math.max(0, rect.top) + Math.min(window.innerHeight, rect.bottom)) / 2;
  if (!scope.contains(document.elementFromPoint(x, y))) return null;
  const left = Math.max(6, Math.min(window.innerWidth - 152, rect.left + rect.width / 2 - 70));
  const top = Math.max(6, Math.min(window.innerHeight - 54, rect.top < 65 ? rect.bottom + 8 : rect.top - 47));
  return {
    symbols: scope.dataset.researchSymbols.split(","),
    excerpt: text,
    left,
    top,
    scope,
    toDay: scope.dataset.researchDay,
  };
}

export function SelectionBubble() {
  const study = useStudy();
  const client = useQueryClient();
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const symbol = useTerminalStore((s) => s.activeSymbol);
  const hide = useTerminalStore(
    (s) => s.privacyMode || s.hideSymbols || s.hideResearch || s.marketMode !== "CN_A"
  );
  const [choice, setChoice] = useState<Choice | null>(null);
  useEffect(() => {
    setChoice(null);
    if (hide) return;
    let frame = 0;
    let tracking = false;
    function reposition() {
      if (!tracking || frame) return;
      frame = requestAnimationFrame(() => {
        frame = 0;
        const choice = read();
        setChoice(choice);
        if (!choice) tracking = false;
      });
    }
    function refresh() {
      tracking = true;
      reposition();
    }
    const key = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      tracking = false;
      cancelAnimationFrame(frame);
      frame = 0;
      setChoice(null);
    };
    document.addEventListener("selectionchange", refresh);
    document.addEventListener("keydown", key);
    window.addEventListener("scroll", reposition, true);
    window.addEventListener("resize", reposition);
    return () => {
      cancelAnimationFrame(frame);
      document.removeEventListener("selectionchange", refresh);
      document.removeEventListener("keydown", key);
      window.removeEventListener("scroll", reposition, true);
      window.removeEventListener("resize", reposition);
    };
  }, [owner, symbol, hide]);
  if (!choice || hide) return null;
  return (
    <button
      className="fixed z-[90] flex h-9 items-center justify-center gap-1.5 rounded-full bg-optic px-3 text-xs font-semibold text-[var(--control-ink)] shadow-lg"
      style={{ left: choice.left, top: choice.top, color: "var(--bg-app)" }}
      onMouseDown={(e) => e.preventDefault()}
      onClick={() => {
        const current = read();
        if (
          current?.scope !== choice.scope ||
          choice.toDay !== current.toDay ||
          choice.excerpt !== current.excerpt ||
          choice.symbols.join() !== current.symbols.join()
        )
          return setChoice(null);
        const focus = current.symbols[0];
        const watch = location.pathname === "/";
        study({
          symbols: current.symbols,
          focus,
          excerpt: current.excerpt,
          source: watch ? "看盘划词" : "投研划词",
          toDay: current.toDay,
          question: "这段判断有哪些可核对的依据？列出反证与资料缺口。",
          ...(watch ? onChart(focus, client) : {}),
        });
        setChoice(null);
        window.getSelection()?.removeAllRanges();
      }}
    >
      <ScanText size={15} />
      研究选中文字
    </button>
  );
}
