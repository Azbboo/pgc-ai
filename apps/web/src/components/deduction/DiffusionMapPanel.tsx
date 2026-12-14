"use client";

import { useEffect, useMemo, useState } from "react";
import * as Dialog from "@/components/shared/ControlledDialog";
import { Cpu, GitBranch, Sparkles, X } from "lucide-react";
import { api } from "@/lib/api";
import { useAuthRedirect } from "@/hooks/useAuthRedirect";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type {
  DiffusionDeepDiveResponse,
  DiffusionLensKey,
  DiffusionLensPayload,
  DiffusionMapData,
} from "@/types/terminal";
import { DiffusionCanvas } from "./DiffusionCanvas";
import {
  DiffusionDropdownBar,
  type PanelViewLens,
  type StageFilter,
} from "./DiffusionDropdownBar";
import { HardwareAnatomyView } from "./HardwareAnatomyView";

const FALLBACK_LENSES: { key: DiffusionLensKey; label: string; desc: string }[] = [
  {
    key: "relative_lag",
    label: "相对滞涨埋伏",
    desc: "按超额纯度剔除伪关联，用相对母主线 5 日滞涨差 + 今日加速度筛选补涨与潜伏细分",
  },
  {
    key: "leader_spillover",
    label: "龙头属性外溢",
    desc: "锁定母主线涨停前排的第二属性标签，捕捉刚被龙头带出新首板/20cm 大阳的外溢细分",
  },
  {
    key: "industry_chain",
    label: "产业链上下游",
    desc: "沿「上游材料 ➔ 核心部件 ➔ 中游设备 ➔ 下游应用」四层产业链全景排布补涨顺序",
  },
];

interface DiffusionMapPanelProps {
  data: DiffusionMapData;
  initialFocusTheme?: string | null;
  onConsumedFocusTheme?: () => void;
  rightCollapsed?: boolean;
  onToggleRight?: () => void;
  sopPicks: string[];
  onSelectStock: (symbol: string, queueItems?: { symbol: string; name: string; tag?: string }[]) => void;
  onAddToPlan: (symbol: string, name: string) => void;
}

/**
 * Flagship Post-Market Review Sub-Screen: 「发酵扩散图」v3
 * - Single-row dropdown menu bar (`▾ 视角` + `▾ 主线` + `▾ 阶段`) maximizing graph & studio stage viewport height
 * - Supports 3 diffusion graph lenses + 20-track panoramic structure/geo/macro breakdown
 */
export function DiffusionMapPanel({
  data,
  initialFocusTheme,
  onConsumedFocusTheme,
  rightCollapsed = false,
  onToggleRight,
  sopPicks,
  onSelectStock,
  onAddToPlan,
}: DiffusionMapPanelProps) {
  const pushToast = useTerminalStore((s) => s.pushToast);
  const accessToken = useAuthStore((s) => s.accessToken);
  const redirectToLogin = useAuthRedirect();

  const [activeLens, setActiveLens] = useState<PanelViewLens>(data.default_lens ?? "relative_lag");
  const [anatomyTrackTitle, setAnatomyTrackTitle] = useState<string>("人形机器人");
  const [stageFilter, setStageFilter] = useState<StageFilter>("ALL");
  const [focusParent, setFocusParent] = useState<string>(() => data.parent_nodes[0]?.label ?? "ALL");
  const [selectedBranchId, setSelectedBranchId] = useState<string | null>(null);
  const [hoverHint, setHoverHint] = useState<string | null>(null);
  const [fullscreen, setFullscreen] = useState(false);

  const [deepDiveLoading, setDeepDiveLoading] = useState(false);
  const [deepDive, setDeepDive] = useState<DiffusionDeepDiveResponse | null>(null);

  const lensesMeta = data.available_lenses && data.available_lenses.length > 0 ? data.available_lenses : FALLBACK_LENSES;
  const isAnatomyMode = activeLens === "anatomy";
  const graphLensKey: DiffusionLensKey = isAnatomyMode ? "industry_chain" : activeLens;

  const activeLensPayload: DiffusionLensPayload = useMemo(() => {
    const picked = data.lenses?.[graphLensKey];
    if (picked) return picked;
    return {
      summary: data.summary,
      parent_nodes: data.parent_nodes,
      branch_nodes: data.branch_nodes,
      stock_nodes: data.stock_nodes,
      links: data.links,
    };
  }, [data, graphLensKey]);

  const activeLensSpec = useMemo(() => {
    if (isAnatomyMode) {
      return {
        key: "industry_chain" as DiffusionLensKey,
        label: "产业结构拆解",
        desc: "20 条高频炒作赛道与题材全景拆解，按部位价值量与 5 日真实位阶定位补涨与滞涨埋伏环节",
      };
    }
    return lensesMeta.find((l) => l.key === activeLens) ?? FALLBACK_LENSES[0];
  }, [lensesMeta, activeLens, isAnatomyMode]);

  useEffect(() => {
    const parents = activeLensPayload.parent_nodes;
    if (parents.length === 0) return;
    if (focusParent !== "ALL" && !parents.some((p) => p.label === focusParent)) {
      setFocusParent(parents[0].label);
      setSelectedBranchId(null);
    }
  }, [activeLensPayload.parent_nodes, focusParent]);

  useEffect(() => {
    if (initialFocusTheme) {
      const matched = activeLensPayload.parent_nodes.find(
        (p) => p.label === initialFocusTheme || p.label.includes(initialFocusTheme)
      );
      setFocusParent(matched ? matched.label : activeLensPayload.parent_nodes[0]?.label ?? "ALL");
      setSelectedBranchId(null);
      setStageFilter("ALL");
      setDeepDive(null);
      onConsumedFocusTheme?.();
    }
  }, [initialFocusTheme, activeLensPayload.parent_nodes, onConsumedFocusTheme]);

  const scopedBranches = useMemo(() => {
    const parentKeep = new Set(
      activeLensPayload.parent_nodes
        .filter((p) => focusParent === "ALL" || p.label === focusParent)
        .map((p) => p.id)
    );
    return activeLensPayload.branch_nodes.filter((b) => parentKeep.has(b.parent_id));
  }, [activeLensPayload, focusParent]);

  const stageCounts = useMemo(
    () => ({
      ALL: scopedBranches.length,
      IGNITING: scopedBranches.filter((b) => b.stage_key === "IGNITING").length,
      LURKING: scopedBranches.filter((b) => b.stage_key === "LURKING").length,
      CLIMAX: scopedBranches.filter((b) => b.stage_key === "CLIMAX").length,
    }),
    [scopedBranches]
  );

  const filtered = useMemo(() => {
    const parentKeep = new Set(
      activeLensPayload.parent_nodes
        .filter((p) => focusParent === "ALL" || p.label === focusParent)
        .map((p) => p.id)
    );
    const branchNodes = activeLensPayload.branch_nodes.filter(
      (b) => parentKeep.has(b.parent_id) && (stageFilter === "ALL" || b.stage_key === stageFilter)
    );
    const branchKeep = new Set(branchNodes.map((b) => b.id));
    const flinks = activeLensPayload.links.filter(
      (l) => parentKeep.has(l.parent_id) && branchKeep.has(l.branch_id)
    );
    const activeStockIds = new Set(flinks.map((l) => l.stock_id));
    const parentNodes = activeLensPayload.parent_nodes.filter((p) => parentKeep.has(p.id));
    const stockNodes = activeLensPayload.stock_nodes.filter((s) => activeStockIds.has(s.id));
    return { parentNodes, branchNodes, stockNodes, links: flinks };
  }, [activeLensPayload, focusParent, stageFilter]);

  const singleParentMode = focusParent !== "ALL" && filtered.parentNodes.length === 1;

  const activeThemeForAi = isAnatomyMode
    ? anatomyTrackTitle
    : focusParent !== "ALL"
    ? focusParent
    : filtered.parentNodes[0]?.label || activeLensPayload.parent_nodes[0]?.label || "";

  const handleAiDeepDive = async () => {
    if (!activeThemeForAi || deepDiveLoading) return;
    if (!accessToken) {
      redirectToLogin("登录后可调用 AI 深挖持续主线的细分扩散与低位埋伏逻辑");
      return;
    }
    setDeepDiveLoading(true);
    try {
      const res = await api.diffusionAiDeepdive(accessToken, activeThemeForAi, data.trade_date, graphLensKey);
      setDeepDive(res);
    } catch {
      pushToast({ title: "细分深挖暂不可用，请稍后重试", tone: "warn" });
    } finally {
      setDeepDiveLoading(false);
    }
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden bg-app text-xs">
      {/* Unified Single-Row Dropdown Menu Bar */}
      <DiffusionDropdownBar
        lensesMeta={lensesMeta}
        activeLens={activeLens}
        isAnatomyMode={isAnatomyMode}
        parentNodes={activeLensPayload.parent_nodes}
        focusParent={focusParent}
        stageFilter={stageFilter}
        stageCounts={stageCounts}
        activeThemeForAi={activeThemeForAi}
        deepDiveLoading={deepDiveLoading}
        rightCollapsed={rightCollapsed}
        onSelectLens={(lens) => {
          setActiveLens(lens);
          setSelectedBranchId(null);
          if (lens !== "anatomy") setStageFilter("ALL");
        }}
        onSelectParent={(label) => {
          setFocusParent(label);
          setSelectedBranchId(null);
        }}
        onSelectStage={(stage) => {
          setStageFilter(stage);
          setSelectedBranchId(null);
        }}
        onAiDeepDive={() => void handleAiDeepDive()}
        onToggleRight={onToggleRight}
        onOpenFullscreen={() => setFullscreen(true)}
      />

      {/* Optional AI Deep-Dive Drawer */}
      {deepDive && (
        <div className="border-b border-gold/35 bg-gold/5 px-3.5 py-2.5 text-[11px]">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-1.5 font-bold text-gold">
              <Sparkles className="h-3.5 w-3.5" />
              「{deepDive.theme_name}」· {activeLensSpec.label} 埋伏推演（{deepDive.engine}）
            </div>
            <button
              type="button"
              onClick={() => setDeepDive(null)}
              className="rounded p-0.5 text-ink2 hover:bg-subtle hover:text-ink1"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
          <div className="mt-1.5 max-h-36 space-y-1 overflow-y-auto whitespace-pre-wrap leading-relaxed text-ink1">
            {deepDive.content}
          </div>
        </div>
      )}

      {/* Main Stage: Either Panoramic Structure/Geo/Macro View OR 3-Column Diffusion Canvas */}
      {isAnatomyMode ? (
        <HardwareAnatomyView
          tradeDate={data.trade_date}
          initialThemeHint={focusParent !== "ALL" ? focusParent : activeLensPayload.parent_nodes[0]?.label ?? null}
          sopPicks={sopPicks}
          onSelectStock={onSelectStock}
          onAddToPlan={onAddToPlan}
          onTrackTitleChange={setAnatomyTrackTitle}
        />
      ) : filtered.branchNodes.length === 0 ? (
        <div className="flex min-h-[260px] flex-1 flex-col items-center justify-center gap-2 p-4 text-xs text-ink2">
          <span>当前视角或阶段筛选下暂无细分扩散分支</span>
          {(stageFilter !== "ALL" || focusParent !== "ALL") && (
            <button
              type="button"
              onClick={() => {
                setStageFilter("ALL");
                setSelectedBranchId(null);
              }}
              className="rounded bg-optic/15 px-2.5 py-1 text-[11px] font-semibold text-optic hover:bg-optic/25"
            >
              显示当前主线全部分支
            </button>
          )}
        </div>
      ) : (
        <DiffusionCanvas
          lensKey={graphLensKey}
          lensDesc={activeLensSpec.desc}
          parentNodes={filtered.parentNodes}
          branchNodes={filtered.branchNodes}
          stockNodes={filtered.stockNodes}
          links={filtered.links}
          singleParentMode={singleParentMode}
          selectedBranchId={selectedBranchId}
          onSelectBranch={setSelectedBranchId}
          onFocusParent={(label) => {
            setFocusParent(label);
            setSelectedBranchId(null);
          }}
          sopPicks={sopPicks}
          onSelectStock={onSelectStock}
          onAddToPlan={onAddToPlan}
          onHoverHint={setHoverHint}
        />
      )}

      {/* Slim Bottom Status Bar */}
      {!isAnatomyMode && (
        <div className="flex shrink-0 items-center justify-between gap-3 border-t border-hairline bg-panel px-3.5 py-1.5 text-[11px]">
          <span className="truncate text-ink1">
            {hoverHint ??
              `【${activeLensSpec.label}】${activeLensSpec.desc} · 点击中栏任意细分卡片可锁定展开完整 5 日低位候选池`}
          </span>
          <div className="hidden shrink-0 items-center gap-3 text-[10px] text-ink2 md:flex">
            <span className="inline-flex items-center gap-1">
              <span className="inline-block h-0.5 w-3 bg-gold" />
              刚初动 / 补涨
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="inline-block h-0.5 w-3 border-t-2 border-dashed border-optic" />
              待轮动 / 潜伏
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="inline-block h-0.5 w-3 bg-up" />
              已高潮 / 锚标
            </span>
          </div>
        </div>
      )}

      {/* Fullscreen Immersive Dialog */}
      <Dialog.Root open={fullscreen} onOpenChange={setFullscreen}>
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 z-40 bg-black/75 backdrop-blur-sm" />
          <Dialog.Content className="fixed inset-4 z-50 flex flex-col overflow-hidden rounded-xl border border-hairline bg-app shadow-2xl outline-none">
            <div className="flex items-center justify-between border-b border-hairline bg-panel px-4 py-2.5">
              <Dialog.Title className="flex items-center gap-2 text-sm font-bold text-ink1">
                {isAnatomyMode ? (
                  <Cpu className="h-4 w-4 text-optic" />
                ) : (
                  <GitBranch className="h-4 w-4 text-gold" />
                )}
                {isAnatomyMode
                  ? `${anatomyTrackTitle} · 产业结构与题材全景图 · ${data.trade_date}`
                  : `主线发酵扩散与细分埋伏图谱 · ${activeLensSpec.label} · ${data.trade_date}`}
              </Dialog.Title>
              <Dialog.Close className="rounded p-1 text-ink2 hover:bg-subtle hover:text-ink1">
                <X className="h-4 w-4" />
              </Dialog.Close>
            </div>
            {isAnatomyMode ? (
              <HardwareAnatomyView
                tradeDate={data.trade_date}
                initialThemeHint={focusParent !== "ALL" ? focusParent : activeLensPayload.parent_nodes[0]?.label ?? null}
                sopPicks={sopPicks}
                onSelectStock={(sym, q) => {
                  setFullscreen(false);
                  onSelectStock(sym, q);
                }}
                onAddToPlan={onAddToPlan}
                onTrackTitleChange={setAnatomyTrackTitle}
              />
            ) : (
              <DiffusionCanvas
                lensKey={graphLensKey}
                lensDesc={activeLensSpec.desc}
                parentNodes={filtered.parentNodes}
                branchNodes={filtered.branchNodes}
                stockNodes={filtered.stockNodes}
                links={filtered.links}
                singleParentMode={singleParentMode}
                selectedBranchId={selectedBranchId}
                onSelectBranch={setSelectedBranchId}
                onFocusParent={(label) => {
                  setFocusParent(label);
                  setSelectedBranchId(null);
                }}
                sopPicks={sopPicks}
                onSelectStock={(sym, q) => {
                  setFullscreen(false);
                  onSelectStock(sym, q);
                }}
                onAddToPlan={onAddToPlan}
                onHoverHint={setHoverHint}
              />
            )}
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
    </div>
  );
}
