"use client";

import { composing } from "@/lib/composition";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { createPortal } from "react-dom";
import {
  ArrowUpRight,
  Check,
  ChevronsUp,
  CopyPlus,
  Layers,
  PanelTop,
  Pin,
  Waypoints,
  RotateCcw,
  X,
} from "lucide-react";
import { useShallow } from "zustand/react/shallow";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { VIEW_LABELS, isUsView } from "@/lib/routes";
import { ResearchShortcuts } from "./WorkspacePreferences";
import { CompactWatchTools } from "./CompactWatchTools";
import { LayoutPresets } from "./LayoutPresets";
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
import { watchScene } from "@/stores/watchScenes";

function titleFor(snapshot: Workspace, search = "") {
  const p = new URLSearchParams(search);
  const day = (snapshot.activeView === "research" ? researchCursor(p) : null) ?? p.get("day");
  const dated = day && /^\d{4}-\d{2}-\d{2}$/.test(day) ? " · " + day.slice(5) : "";
  if (snapshot.activeView === "theme") return (p.get("name")?.slice(0, 10) || "市场主线") + dated;
  if (snapshot.activeView === "screener")
    return (p.get("mode") === "auction" ? "竞价选股" : p.get("name")?.slice(0, 10) || "智能选股") + dated;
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

type TabsProps = { toolsHost: HTMLDivElement | null };

export function WorkspaceTabs({ toolsHost }: TabsProps) {
  const owner = useAuthStore((s) => s.authUser?.user_id);
  return <WorkspaceTabStrip key={owner ?? "guest"} toolsHost={toolsHost} />;
}

function WorkspaceTabStrip({ toolsHost }: TabsProps) {
  const current = useTerminalStore(useShallow(captureWorkspace));
  const scene = watchScene(current);
  const switchScene = useTerminalStore((s) => s.selectWatchScene);
  const fallback = useAuthStore((s) => (s.authUser ? "watchlist" : "strong"));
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
  if (mask || current.activeView === "replay") return null;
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

  const watch = current.activeView === "watch";
  const newWindow = windowHref(current, search);
  const tools = (
    <>
      {closed && (
        <button
          className="desk-button"
          aria-label="恢复上个标签"
          title="恢复上个标签"
          onClick={() => {
            select(closed, [...items, closed]);
            setClosed(null);
          }}
        >
          <RotateCcw size={16} />
          {!watch && <span>恢复标签</span>}
        </button>
      )}
      <button
        className="desk-button hidden md:inline-flex"
        aria-label="新标签"
        title="新建看盘标签并搜索股票"
        onClick={duplicate}
      >
        <CopyPlus size={16} />
        <span>新标签</span>
      </button>
      <a
        className="desk-button hidden md:inline-flex"
        href={newWindow}
        target="_blank"
        rel="noopener noreferrer"
        aria-label="在新窗口打开当前页面"
        title="在新窗口打开当前页面"
      >
        <ArrowUpRight size={17} />
        {!watch && <span>新窗口</span>}
      </a>
    </>
  );
  return (
    <>
      {!watch && toolsHost && createPortal(tools, toolsHost)}
      {(watch || items.length > 1) && (
        <div className={`pgc-workbar shrink-0 text-xs text-ink2 ${watch ? "" : "hidden md:block"}`}>
          {items.length > 1 && (
            <div
              ref={strip}
              role="group"
              aria-label="工作标签"
              className="pgc-sheets hidden h-8 items-center gap-1 overflow-x-auto px-2 md:flex"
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
          {watch && (
            <div className="pgc-watch-scenes flex h-8 items-center gap-1.5 overflow-x-auto whitespace-nowrap px-2.5 [scrollbar-width:none]">
              <div role="group" aria-label="看盘视图" className="pgc-scene-tabs flex items-center gap-0.5">
                <button
                  className="desk-button"
                  aria-label="今日总览"
                  aria-pressed={scene === "overview"}
                  onClick={() => switchScene("overview")}
                >
                  <PanelTop size={14} />
                  <span className="pgc-full-label">今日总览</span>
                  <span className="pgc-short-label">总览</span>
                </button>
                <button
                  className="desk-button"
                  aria-label="实盘看盘"
                  aria-pressed={scene === "single"}
                  onClick={() => switchScene("single", fallback)}
                >
                  <span className="pgc-full-label">实盘看盘</span>
                  <span className="pgc-short-label">看盘</span>
                </button>
                <button
                  className="desk-button"
                  aria-pressed={scene === "auction"}
                  onClick={() => switchScene("auction", fallback)}
                >
                  竞价
                </button>
                <button
                  className="desk-button"
                  aria-pressed={scene === "compare"}
                  aria-label={
                    scene === "compare" && current.chartLayoutMode === "dual" ? "四股同看" : "多股对比"
                  }
                  title={
                    scene === "compare"
                      ? current.chartLayoutMode === "dual"
                        ? "改为四股同看"
                        : "改为双股对比"
                      : "恢复上次多股对比"
                  }
                  onClick={() =>
                    switchScene(
                      scene !== "compare" ? "compare" : current.chartLayoutMode === "dual" ? "quad" : "dual",
                      fallback
                    )
                  }
                >
                  <Layers size={14} />
                  {scene === "compare" && current.chartLayoutMode === "dual" ? (
                    <>
                      <span className="pgc-full-label">四股同看</span>
                      <span className="pgc-short-label">同看</span>
                    </>
                  ) : (
                    <>
                      <span className="pgc-full-label">多股对比</span>
                      <span className="pgc-short-label">对比</span>
                    </>
                  )}
                </button>
              </div>
              <span aria-hidden="true" className="hidden md:block desk-separator" />
              <Link
                className="desk-button replay-entry"
                aria-label="强弱回放"
                href={"/replay?focus=" + encodeURIComponent(current.activeSymbol)}
              >
                <Waypoints size={14} />
                <span className="pgc-full-label">强弱回放</span>
                <span className="pgc-short-label">回放</span>
              </Link>
              <CompactWatchTools />
              <div className="pgc-watch-desktop-tools">
                <button
                  className="desk-button"
                  onClick={() => useTerminalStore.getState().setActiveView("research")}
                >
                  个股研究
                  <ArrowUpRight size={13} />
                </button>
                <ResearchShortcuts />
                <LayoutPresets />
                <button
                  className="desk-button hidden lg:inline-flex"
                  aria-pressed={current.focusMode}
                  onClick={() => useTerminalStore.getState().toggleFocusMode()}
                >
                  {current.focusMode ? <Check size={14} /> : <ChevronsUp size={14} />}专注
                </button>
                <span className="flex-1" />
                {tools}
              </div>
            </div>
          )}
        </div>
      )}
    </>
  );
}
