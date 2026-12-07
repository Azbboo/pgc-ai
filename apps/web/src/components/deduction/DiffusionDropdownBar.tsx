"use client";

import { useEffect, useRef, useState } from "react";
import {
  Check,
  ChevronDown,
  Cpu,
  Flame,
  GitBranch,
  Layers,
  Maximize2,
  PanelRightClose,
  PanelRightOpen,
  Radar,
  Sparkles,
  Target,
  Workflow,
} from "lucide-react";
import { fmtPct } from "@/lib/formatters";
import type {
  DiffusionLensKey,
  DiffusionParentNode,
  DiffusionStageKey,
} from "@/types/terminal";
import { safeNum } from "./DiffusionCards";

export type StageFilter = "ALL" | DiffusionStageKey;
export type PanelViewLens = DiffusionLensKey | "anatomy";

interface LensOption {
  key: DiffusionLensKey;
  label: string;
  desc: string;
}

interface DiffusionDropdownBarProps {
  lensesMeta: LensOption[];
  activeLens: PanelViewLens;
  isAnatomyMode: boolean;
  parentNodes: DiffusionParentNode[];
  focusParent: string;
  stageFilter: StageFilter;
  stageCounts: Record<StageFilter, number>;
  activeThemeForAi: string;
  deepDiveLoading: boolean;
  rightCollapsed: boolean;
  onSelectLens: (lens: PanelViewLens) => void;
  onSelectParent: (parentLabel: string) => void;
  onSelectStage: (stage: StageFilter) => void;
  onAiDeepDive: () => void;
  onToggleRight?: () => void;
  onOpenFullscreen: () => void;
}

const LENS_ICONS: Record<DiffusionLensKey, typeof Radar> = {
  relative_lag: Radar,
  leader_spillover: Flame,
  industry_chain: Workflow,
};

/**
 * Unified Single-Row Dropdown Menu Toolbar for 「发酵扩散图」:
 * Consolidates 3 stacked selector strips (4 Lens buttons + Mainline pills + Stage pills)
 * into 3 crisp dropdown menus (`▾ 视角` + `▾ 主线` + `▾ 阶段`) + right action controls.
 */
export function DiffusionDropdownBar({
  lensesMeta,
  activeLens,
  isAnatomyMode,
  parentNodes,
  focusParent,
  stageFilter,
  stageCounts,
  activeThemeForAi,
  deepDiveLoading,
  rightCollapsed,
  onSelectLens,
  onSelectParent,
  onSelectStage,
  onAiDeepDive,
  onToggleRight,
  onOpenFullscreen,
}: DiffusionDropdownBarProps) {
  const [openMenu, setOpenMenu] = useState<"lens" | "mainline" | "stage" | null>(null);
  const barRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!openMenu) return;
    const onOutside = (e: MouseEvent) => {
      if (barRef.current && !barRef.current.contains(e.target as Node)) {
        setOpenMenu(null);
      }
    };
    document.addEventListener("mousedown", onOutside);
    return () => document.removeEventListener("mousedown", onOutside);
  }, [openMenu]);

  const activeLensOption = isAnatomyMode
    ? { label: "产业结构拆解", icon: Cpu }
    : (() => {
        const hit = lensesMeta.find((l) => l.key === activeLens);
        return {
          label: hit?.label ?? "相对滞涨埋伏",
          icon: LENS_ICONS[activeLens as DiffusionLensKey] ?? Layers,
        };
      })();
  const ActiveLensIcon = activeLensOption.icon;

  const activeParentNode =
    focusParent === "ALL" ? null : parentNodes.find((p) => p.label === focusParent) ?? null;

  const stageItems: { id: StageFilter; label: string; dotClass: string; icon: typeof GitBranch }[] = [
    { id: "ALL", label: "全部阶段", dotClass: "bg-ink2", icon: GitBranch },
    { id: "IGNITING", label: "今日刚初动", dotClass: "bg-gold", icon: Flame },
    { id: "LURKING", label: "低位待轮动", dotClass: "bg-optic", icon: Radar },
    { id: "CLIMAX", label: "已高潮前排", dotClass: "bg-up", icon: Target },
  ];
  const activeStageItem = stageItems.find((s) => s.id === stageFilter) ?? stageItems[0];

  return (
    <div
      ref={barRef}
      className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-hairline bg-rail px-3 py-1.5 text-xs"
    >
      {/* LEFT: 3 Clean Dropdown Menus */}
      <div className="flex flex-wrap items-center gap-1.5">
        {/* 1. Lens Dropdown */}
        <div className="relative">
          <button
            type="button"
            onClick={() => setOpenMenu((m) => (m === "lens" ? null : "lens"))}
            className={`flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-[11px] font-bold transition-colors ${
              isAnatomyMode
                ? "border-optic/70 bg-optic/12 text-optic"
                : "border-gold/65 bg-gold/12 text-gold"
            }`}
          >
            <ActiveLensIcon className="h-3.5 w-3.5" />
            <span className="text-[10px] font-medium opacity-75">视角</span>
            <span>{activeLensOption.label}</span>
            <ChevronDown
              className={`h-3 w-3 opacity-80 transition-transform ${openMenu === "lens" ? "rotate-180" : ""}`}
            />
          </button>

          {openMenu === "lens" && (
            <div className="absolute left-0 top-full z-50 mt-1.5 w-[310px] max-w-[90vw] rounded-xl border border-hairline bg-panel p-1.5 shadow-2xl">
              <div className="px-2 py-1 text-[10px] font-semibold text-ink3">切换扩散与拆解视角</div>
              {lensesMeta.map((lens) => {
                const Icon = LENS_ICONS[lens.key] ?? Layers;
                const selected = activeLens === lens.key;
                return (
                  <button
                    key={lens.key}
                    type="button"
                    onClick={() => {
                      onSelectLens(lens.key);
                      setOpenMenu(null);
                    }}
                    className={`flex w-full items-start gap-2 rounded-lg px-2.5 py-2 text-left transition-colors ${
                      selected ? "bg-gold/12 text-gold" : "text-ink1 hover:bg-subtle"
                    }`}
                  >
                    <Icon className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center justify-between text-[11.5px] font-bold">
                        <span>{lens.label}</span>
                        {selected && <Check className="h-3.5 w-3.5" />}
                      </div>
                      <p className="mt-0.5 text-[10px] leading-snug text-ink2">{lens.desc}</p>
                    </div>
                  </button>
                );
              })}

              <div className="my-1 border-t border-hairline" />

              <button
                type="button"
                onClick={() => {
                  onSelectLens("anatomy");
                  setOpenMenu(null);
                }}
                className={`flex w-full items-start gap-2 rounded-lg px-2.5 py-2 text-left transition-colors ${
                  isAnatomyMode ? "bg-optic/12 text-optic" : "text-ink1 hover:bg-subtle"
                }`}
              >
                <Cpu className="mt-0.5 h-3.5 w-3.5 shrink-0 text-optic" />
                <div className="min-w-0 flex-1">
                  <div className="flex items-center justify-between text-[11.5px] font-bold">
                    <span className="flex items-center gap-1.5">
                      产业结构拆解
                      <span className="font-mono-num rounded bg-optic/15 px-1 text-[9px] text-optic">
                        21+图谱
                      </span>
                    </span>
                    {isAnatomyMode && <Check className="h-3.5 w-3.5" />}
                  </div>
                  <p className="mt-0.5 text-[10px] leading-snug text-ink2">
                    11 条写实实物结构拆解 + 4 张地缘地理地图 + 5 条热门题材传导图谱
                  </p>
                </div>
              </button>
            </div>
          )}
        </div>

        {/* 2. Mainline Dropdown (hidden in Anatomy mode which has its own 20-track menu) */}
        {!isAnatomyMode && (
          <div className="relative">
            <button
              type="button"
              onClick={() => setOpenMenu((m) => (m === "mainline" ? null : "mainline"))}
              className="flex items-center gap-1.5 rounded-lg border border-hairline bg-panel px-2.5 py-1 text-[11px] font-semibold text-ink1 transition-colors hover:border-up/50"
            >
              <span className="text-[10px] text-ink3">主线</span>
              <span className="font-bold">
                {focusParent === "ALL" ? `全部总览 (${parentNodes.length})` : focusParent}
              </span>
              {activeParentNode && (
                <span
                  className={`font-mono-num text-[10.5px] font-bold ${
                    safeNum(activeParentNode.pct_chg) >= 0 ? "text-up" : "text-down"
                  }`}
                >
                  {fmtPct(activeParentNode.pct_chg)}
                </span>
              )}
              <ChevronDown
                className={`h-3 w-3 text-ink2 transition-transform ${openMenu === "mainline" ? "rotate-180" : ""}`}
              />
            </button>

            {openMenu === "mainline" && (
              <div className="absolute left-0 top-full z-50 mt-1.5 w-60 rounded-xl border border-hairline bg-panel p-1.5 shadow-2xl">
                <div className="px-2 py-1 text-[10px] font-semibold text-ink3">聚焦当日领涨主线</div>
                <div className="max-h-64 space-y-0.5 overflow-y-auto">
                  {parentNodes.map((p) => {
                    const selected = focusParent === p.label;
                    const up = safeNum(p.pct_chg) >= 0;
                    return (
                      <button
                        key={p.id}
                        type="button"
                        onClick={() => {
                          onSelectParent(p.label);
                          setOpenMenu(null);
                        }}
                        className={`flex w-full items-center justify-between rounded-lg px-2.5 py-1.5 text-left text-[11px] transition-colors ${
                          selected
                            ? "bg-up/12 font-bold text-up"
                            : "text-ink1 hover:bg-subtle"
                        }`}
                      >
                        <span className="truncate">{p.label}</span>
                        <span className={`font-mono-num font-bold ${up ? "text-up" : "text-down"}`}>
                          {fmtPct(p.pct_chg)}
                        </span>
                      </button>
                    );
                  })}
                </div>
                <div className="my-1 border-t border-hairline" />
                <button
                  type="button"
                  onClick={() => {
                    onSelectParent("ALL");
                    setOpenMenu(null);
                  }}
                  className={`flex w-full items-center justify-between rounded-lg px-2.5 py-1.5 text-[11px] font-semibold transition-colors ${
                    focusParent === "ALL" ? "bg-optic/15 text-optic" : "text-ink2 hover:bg-subtle hover:text-ink1"
                  }`}
                >
                  <span>全部主线总览</span>
                  <span className="font-mono-num text-[10px]">{parentNodes.length}条</span>
                </button>
              </div>
            )}
          </div>
        )}

        {/* 3. Stage Filter Dropdown (hidden in Anatomy mode) */}
        {!isAnatomyMode && (
          <div className="relative">
            <button
              type="button"
              onClick={() => setOpenMenu((m) => (m === "stage" ? null : "stage"))}
              className="flex items-center gap-1.5 rounded-lg border border-hairline bg-panel px-2.5 py-1 text-[11px] font-semibold text-ink1 transition-colors hover:border-optic/50"
            >
              <span className={`h-1.5 w-1.5 rounded-full ${activeStageItem.dotClass}`} />
              <span>{activeStageItem.label}</span>
              <span className="font-mono-num rounded bg-subtle px-1 text-[9.5px] text-ink2">
                {stageCounts[stageFilter]}
              </span>
              <ChevronDown
                className={`h-3 w-3 text-ink2 transition-transform ${openMenu === "stage" ? "rotate-180" : ""}`}
              />
            </button>

            {openMenu === "stage" && (
              <div className="absolute left-0 top-full z-50 mt-1.5 w-48 rounded-xl border border-hairline bg-panel p-1.5 shadow-2xl">
                {stageItems.map((s) => {
                  const Icon = s.icon;
                  const selected = stageFilter === s.id;
                  return (
                    <button
                      key={s.id}
                      type="button"
                      onClick={() => {
                        onSelectStage(s.id);
                        setOpenMenu(null);
                      }}
                      className={`flex w-full items-center justify-between rounded-lg px-2.5 py-1.5 text-[11px] transition-colors ${
                        selected ? "bg-optic/12 font-bold text-optic" : "text-ink2 hover:bg-subtle hover:text-ink1"
                      }`}
                    >
                      <span className="flex items-center gap-1.5">
                        <Icon className="h-3 w-3" />
                        {s.label}
                      </span>
                      <span className="font-mono-num text-[10px]">{stageCounts[s.id]}</span>
                    </button>
                  );
                })}
              </div>
            )}
          </div>
        )}
      </div>

      {/* RIGHT: Compact Action Controls */}
      <div className="flex flex-wrap items-center gap-1.5">
        <button
          type="button"
          disabled={!activeThemeForAi || deepDiveLoading}
          onClick={onAiDeepDive}
          className="flex items-center gap-1 rounded-md border border-gold/50 bg-gold/15 px-2.5 py-1 text-[10.5px] font-bold text-gold transition-colors hover:bg-gold hover:text-slate-950 disabled:opacity-40"
        >
          <Sparkles className="h-3 w-3" />
          {deepDiveLoading ? "推演中..." : `AI 深挖「${activeThemeForAi.slice(0, 6)}」`}
        </button>

        {onToggleRight && (
          <button
            type="button"
            onClick={onToggleRight}
            title={rightCollapsed ? "恢复右侧操盘舱" : "收起右侧操盘舱获得超宽画布"}
            className={`hidden items-center gap-1 rounded-md border px-2 py-1 text-[10.5px] font-semibold transition-colors lg:flex ${
              rightCollapsed
                ? "border-optic/60 bg-optic/15 text-optic"
                : "border-hairline bg-panel text-ink1 hover:border-optic/60 hover:text-optic"
            }`}
          >
            {rightCollapsed ? <PanelRightOpen className="h-3 w-3" /> : <PanelRightClose className="h-3 w-3" />}
            {rightCollapsed ? "展开右侧" : "宽屏沉浸"}
          </button>
        )}

        <button
          type="button"
          onClick={onOpenFullscreen}
          className="flex items-center gap-1 rounded-md border border-hairline bg-panel px-2 py-1 text-[10.5px] font-medium text-ink1 hover:border-optic/60 hover:text-optic"
        >
          <Maximize2 className="h-3 w-3" />
          全屏大图
        </button>
      </div>
    </div>
  );
}
