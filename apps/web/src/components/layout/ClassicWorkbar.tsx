"use client";

import Link from "next/link";
import { createPortal } from "react-dom";
import {
  ArrowUpRight, Check, ChevronsUp, CopyPlus, Layers, PanelTop, ReceiptText, RotateCcw, Waypoints, type LucideIcon,
} from "lucide-react";
import type { useMarketDate } from "@/hooks/useMarketDate";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { watchScene, type WatchScene } from "@/stores/watchScenes";
import { CompactWatchTools } from "./CompactWatchTools";
import { LayoutPresets } from "./LayoutPresets";
import { ResearchShortcuts } from "./WorkspacePreferences";
import type { WorkspaceControls } from "./WorkspaceTabs";
import { toolHref } from "./flightDeckModel";
import css from "./ClassicWorkbar.module.css";

type ClassicProps = {
  controls: WorkspaceControls;
  date: ReturnType<typeof useMarketDate>;
  toolsHost: HTMLDivElement | null;
  onOpenQuickFill?: () => void;
};

function TabTools({ duplicate, restore, newWindow }: WorkspaceControls) {
  if (!newWindow) return null;
  return (
    <>
      {restore && (
        <button className="desk-button" aria-label="恢复上个标签" title="恢复上个标签" onClick={restore}>
          <RotateCcw size={16} /><span>恢复标签</span>
        </button>
      )}
      <button className="desk-button" aria-label="新标签" title="新建看盘标签并搜索股票" onClick={duplicate}>
        <CopyPlus size={16} /><span>新标签</span>
      </button>
      <a
        className="desk-button"
        href={newWindow}
        target="_blank"
        rel="noopener noreferrer"
        aria-label="在新窗口打开当前页面"
        title="在新窗口打开当前页面"
      >
        <ArrowUpRight size={17} /><span>新窗口</span>
      </a>
    </>
  );
}

function WatchScenes({ current }: Pick<WorkspaceControls, "current">) {
  const scene = watchScene(current);
  const dual = scene === "compare" && current.chartLayoutMode === "dual";
  const fallback = useAuthStore((s) => s.authUser ? "watchlist" : "strong");
  const select = useTerminalStore((s) => s.selectWatchScene);
  const scenes = [
    { id: "overview", label: "今日总览", short: "总览", Icon: PanelTop },
    { id: "single", label: "实盘看盘", short: "看盘" },
    { id: "auction", label: "竞价矩阵", short: "竞价" },
    { id: "compare", label: dual ? "四股同看" : "多股对比", short: dual ? "同看" : "对比", Icon: Layers },
  ] satisfies { id: WatchScene; label: string; short: string; Icon?: LucideIcon }[];

  return (
    <div role="group" aria-label="看盘视图" className={css.scenes}>
      {scenes.map(({ id, label, short, Icon }) => {
        const cycle = id === "compare" && scene === "compare";
        return (
          <button
            key={id}
            aria-label={label}
            aria-pressed={scene === id}
            title={cycle ? (dual ? "改为四股同看" : "改为双股对比") : label}
            onClick={() => select(cycle ? (dual ? "quad" : "dual") : id, fallback)}
          >
            {Icon && <Icon size={14} />}
            <span className={css.full}>{label}</span>
            <span className={css.short}>{short}</span>
          </button>
        );
      })}
    </div>
  );
}

export function ClassicWorkbar({ controls, date, toolsHost, onOpenQuickFill }: ClassicProps) {
  const { current } = controls;
  const hidden = useTerminalStore((s) => s.hideSymbols);
  const toggleFocus = useTerminalStore((s) => s.toggleFocusMode);
  if (hidden || current.activeView === "replay") return null;
  if (current.activeView !== "watch") {
    return toolsHost && createPortal(<TabTools {...controls} />, toolsHost);
  }

  return (
    <div className={`pgc-workbar pgc-watch-scenes ${css.bar}`} data-historical={!!date.day}>
      <WatchScenes current={current} />
      <div className={css.desktop}>
        <span className="desk-separator" />
        <Link className="desk-button" href="/echelon" aria-label="连板梯队">
          <span className={css.full}>连板梯队</span><span className={css.short}>梯队</span>
        </Link>
        <Link className="desk-button" href="/atlas" aria-label="产业全景">
          <span className={css.full}>产业全景</span><span className={css.short}>全景</span>
        </Link>
        <Link className="desk-button replay-entry" aria-label="强弱回放" href={toolHref("/replay", current.activeSymbol)}>
          <Waypoints size={14} />
          <span className={css.full}>强弱回放</span><span className={css.short}>回放</span>
        </Link>
        <Link className="desk-button" href="/research" aria-label="个股研究">
          <span className={css.full}>个股研究</span><span className={css.short}>研究</span>
          <ArrowUpRight size={13} />
        </Link>
        <span className="flex-1" />
        <ResearchShortcuts />
        <LayoutPresets />
        <button className="desk-button" aria-pressed={current.focusMode} onClick={toggleFocus} title="专注 (F)">
          {current.focusMode ? <Check size={14} /> : <ChevronsUp size={14} />}专注
        </button>
      </div>
      {onOpenQuickFill && (
        <button
          className={css.quick}
          onClick={onOpenQuickFill}
          data-tour="quick-fill"
          aria-label="速记成交"
          aria-keyshortcuts="B"
          title="盘中速记成交 (B)"
        >
          <ReceiptText size={14} />
          <span className={css.full}>速记成交</span><span className={css.short}>速记</span>
        </button>
      )}
      <div className={`${css.desktop} ${css.tabs}`}>
        <TabTools {...controls} />
      </div>
      <div className="md:hidden"><CompactWatchTools /></div>
    </div>
  );
}
