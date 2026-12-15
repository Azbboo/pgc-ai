"use client";

import { composing } from "@/lib/composition";
import { useSearchParams } from "next/navigation";
import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { Pin, X } from "lucide-react";
import { useShallow } from "zustand/react/shallow";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { VIEW_LABELS, isUsView } from "@/lib/routes";
import { useAuthStore } from "@/stores/useAuthStore";

import {
  captureWorkspace,
  newTab,
  remember,
  restoreDay,
  tabState,
  windowHref,
  type Sheet,
  type Workspace,
} from "@/stores/workspaceTabs";
import { researchCursor } from "@/lib/marketDate";

function titleFor(snapshot: Workspace, search = "") {
  const p = new URLSearchParams(search);
  const day = (snapshot.activeView === "research" ? researchCursor(p) : null) ?? p.get("day");
  const dated = day && /^\d{4}-\d{2}-\d{2}$/.test(day) ? " · " + day.slice(5) : "";
  if (snapshot.activeView === "theme") return (p.get("name")?.slice(0, 10) || "市场主线") + dated;
  if (snapshot.activeView === "screener")
    return (p.get("mode") === "auction" ? "竞价选股" : p.get("name")?.slice(0, 10) || VIEW_LABELS.screener) + dated;
  if (snapshot.activeView === "review" || snapshot.activeView === "echelon")
    return (
      VIEW_LABELS[snapshot.activeView] +
      (snapshot.historicalDay ? " · " + snapshot.historicalDay.slice(5) : "")
    );
  if (snapshot.activeView === "research" && p.get("tab") === "tasks") return "研究核验";
  if (snapshot.activeView === "us_stocks") {
    const zone = p.get("zone");
    if (zone === "world") return "全球观察";
    if (zone === "directory") return "证券目录";
    if (zone === "studies") return "计划核验";
    if (zone === "financials") return snapshot.usSelectedSymbol + " · 财报研究";
  }
  if (isUsView(snapshot.activeView)) {
    const title = VIEW_LABELS[snapshot.activeView];
    return (
      snapshot.usSelectedSymbol +
      " · " +
      title +
      (snapshot.activeView === "us_options" && snapshot.usSelectedExpiration
        ? " " + snapshot.usSelectedExpiration.slice(5)
        : "")
    );
  }
  if (snapshot.activeView === "watch") {
    if (snapshot.watchPanel === "overview") return "今日总览";
    return (
      snapshot.activeSymbol.split(".")[0] +
      " · " +
      (snapshot.chartLayoutMode === "quad"
        ? "四股"
        : snapshot.chartLayoutMode === "dual"
          ? "对比"
          : snapshot.leftTab === "auction"
            ? "竞价"
            : { day: "日线", week: "周线", month: "月线", intraday: "分时" }[snapshot.klinePeriod])
    );
  }
  return (
    VIEW_LABELS[snapshot.activeView] +
    (snapshot.activeView === "research"
      ? " · " + snapshot.activeSymbol.split(".")[0] + (p.get("cutoff") ? dated : "")
      : "")
  );
}

export type WorkspaceControls = {
  current: Workspace;
  search: string;
  duplicate: () => void;
  restore?: () => void;
  newWindow: string | null;
};

type TabsProps = { children: (controls: WorkspaceControls) => React.ReactNode };

export function WorkspaceTabs({ children }: TabsProps) {
  const owner = useAuthStore((s) => s.authUser?.user_id);
  return <WorkspaceTabStrip key={owner ?? "guest"}>{children}</WorkspaceTabStrip>;
}

function WorkspaceTabStrip({ children }: TabsProps) {
  const current = useTerminalStore(useShallow(captureWorkspace));
  const mask = useTerminalStore((s) => s.hideSymbols);
  const search = useSearchParams().toString();
  const active = useTerminalStore((s) => s.sheetId);
  const [sheets, setSheets] = useState<Sheet[]>([{ id: active, pinned: false, snapshot: current }]);
  const [closed, setClosed] = useState<Sheet | null>(null);
  const sequence = useRef(active + 1);
  const strip = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const group = strip.current;
    const button = group?.querySelector<HTMLElement>('[aria-pressed="true"]');
    button?.parentElement?.scrollIntoView({ block: "nearest", inline: "nearest" });
    if (group && group.contains(document.activeElement)) button?.focus({ preventScroll: true });
  }, [active, sheets.length]);
  const dragging = useRef<number | null>(null);
  const openSearch = useTerminalStore((s) => s.setCommandPaletteOpen);
  const pushToast = useTerminalStore((s) => s.pushToast);
  if (current.activeView === "replay") return null;
  const items = sheets.map((t) => (t.id === active ? { ...t, snapshot: current } : t));

  function saveCurrent(next: Sheet[]) {
    setSheets(next.map((item) => (item.id === active ? remember(item) : item)));
  }

  function select(t: Sheet, next: Sheet[]) {
    if (t.id === active) return;
    saveCurrent(next);
    useTerminalStore.setState(tabState(t));
    restoreDay(useTerminalStore.getState(), t.snapshot.historicalDay);
  }

  function duplicate() {
    const t = newTab(current, sequence.current++);
    select(t, [...items, t]);
    openSearch(true);
  }

  function navigate(event: KeyboardEvent<HTMLButtonElement>, tab: Sheet) {
    if (event.altKey || event.metaKey || event.ctrlKey || composing(event.nativeEvent)) return;
    const index = items.indexOf(tab);
    const pos = { ArrowRight: index + 1, ArrowLeft: index - 1, End: items.length - 1, Home: 0 }[
      event.key as "ArrowRight" | "ArrowLeft" | "End" | "Home"
    ];
    if (pos == null && event.key !== "Delete") return;
    event.preventDefault();
    event.stopPropagation();
    if (event.key === "Delete") close(tab);
    else select(items[(pos + items.length) % items.length], items);
  }

  function close(t: Sheet) {
    if (items.length < 2 || t.pinned) return;
    const rest = items.filter((x) => x.id !== t.id);
    setClosed(active === t.id ? remember(t) : t);
    if (active === t.id) select(rest[Math.max(0, items.indexOf(t) - 1)], rest);
    else setSheets(rest);
  }

  function pin(t: Sheet) {
    setSheets(
      items
        .map((x) => (x.id === t.id ? { ...x, pinned: !x.pinned } : x))
        .sort((a, b) => Number(b.pinned) - Number(a.pinned))
    );
    pushToast({ title: t.pinned ? "已取消固定" : "标签已置顶，取消固定后可关闭", tone: "info" });
  }

  function restore() {
    if (!closed) return;
    select(closed, [...items, closed]);
    setClosed(null);
  }

  return (
    <>
      {!mask && items.length > 1 && (
        <div
          ref={strip}
          role="group"
          aria-label="工作标签"
          className="pgc-sheets hidden h-8 shrink-0 items-center bg-rail text-xs text-ink2 gap-1 overflow-x-auto px-2 md:flex"
        >
          {items.map((t) => (
            <div
              key={t.id}
              draggable
              onDragStart={() => {
                dragging.current = t.id;
              }}
              onDragOver={(e) => e.preventDefault()}
              onDragEnd={() => {
                dragging.current = null;
              }}
              onDrop={(e) => {
                e.preventDefault();
                const moving = items.find((x) => x.id === dragging.current);
                if (!moving || moving.pinned !== t.pinned) return;
                const next = items.filter((x) => x !== moving);
                next.splice(items.indexOf(t), 0, moving);
                setSheets(next);
              }}
              className="pgc-sheet flex h-7 shrink-0 items-center gap-0.5 rounded-lg px-1"
              data-active={t.id === active}
            >
              <button
                title={t.pinned ? "取消固定" : "固定标签"}
                onClick={() => pin(t)}
                className="p-1 hover:text-ink1"
              >
                <Pin size={12} fill={t.pinned ? "currentColor" : "none"} />
              </button>
              <button
                aria-pressed={t.id === active}
                className="font-mono-num h-full px-1"
                onKeyDown={(e) => navigate(e, t)}
                onClick={() => select(t, items)}
              >
                {titleFor(t.snapshot, t.id === active ? search : t.search)}
              </button>
              {!t.pinned && (
                <button title="关闭标签" onClick={() => close(t)} className="p-1 hover:text-ink1">
                  <X size={13} />
                </button>
              )}
            </div>
          ))}
        </div>
      )}
      {children({
        current,
        search,
        duplicate,
        restore: !mask && closed ? restore : undefined,
        newWindow: mask ? null : windowHref(current, search),
      })}
    </>
  );
}
