"use client";

import { useCallback, useLayoutEffect, useMemo, useRef, useState } from "react";
import { ArrowLeft, Flame, Layers, Radar, Target } from "lucide-react";
import type {
  DiffusionBranchNode,
  DiffusionLensKey,
  DiffusionLinkItem,
  DiffusionParentNode,
  DiffusionStockNode,
} from "@/types/terminal";
import {
  DiffusionBranchCard,
  DiffusionParentCard,
  DiffusionStockCard,
  roleBadgeStyle,
  safeNum,
  stageAccent,
  type DisplayStockCard,
} from "./DiffusionCards";

interface CurveSegment {
  key: string;
  d: string;
  x1: number;
  y1: number;
  x2: number;
  y2: number;
  stroke: string;
  dashed: boolean;
  width: number;
  fromId: string;
  toId: string;
  branchId: string;
  parentId: string;
  stockId?: string;
}

interface DiffusionCanvasProps {
  lensKey: DiffusionLensKey;
  lensDesc: string;
  parentNodes: DiffusionParentNode[];
  branchNodes: DiffusionBranchNode[];
  stockNodes: DiffusionStockNode[];
  links: DiffusionLinkItem[];
  singleParentMode: boolean;
  selectedBranchId: string | null;
  onSelectBranch: (branchId: string | null) => void;
  onFocusParent: (parentLabel: string) => void;
  sopPicks: string[];
  onSelectStock: (symbol: string, queueItems?: { symbol: string; name: string; tag?: string }[]) => void;
  onAddToPlan: (symbol: string, name: string) => void;
  onHoverHint?: (hint: string | null) => void;
}

/**
 * Flagship 3-Column Native DOM Card Canvas + ResizeObserver Adaptive Bezier Link Layer.
 * - Crisp typography at every viewport size (zero fixed-viewBox SVG text shrinkage)
 * - Click any branch card to lock and expand its full 6~8 verified 5-day candidate pool
 */
export function DiffusionCanvas({
  lensKey,
  lensDesc,
  parentNodes,
  branchNodes,
  stockNodes,
  links,
  singleParentMode,
  selectedBranchId,
  onSelectBranch,
  onFocusParent,
  sopPicks,
  onSelectStock,
  onAddToPlan,
  onHoverHint,
}: DiffusionCanvasProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const nodeElMapRef = useRef<Map<string, HTMLElement>>(new Map());
  const [hoverNodeId, setHoverNodeId] = useState<string | null>(null);
  const [svgSize, setSvgSize] = useState<{ w: number; h: number }>({ w: 0, h: 0 });
  const [curves, setCurves] = useState<CurveSegment[]>([]);

  const registerNode = useCallback((id: string, el: HTMLElement | null) => {
    if (el) nodeElMapRef.current.set(id, el);
    else nodeElMapRef.current.delete(id);
  }, []);

  const handleHover = useCallback(
    (id: string | null, hint: string | null) => {
      setHoverNodeId(id);
      onHoverHint?.(hint);
    },
    [onHoverHint]
  );

  const selectedBranch = useMemo(
    () => (selectedBranchId ? branchNodes.find((b) => b.id === selectedBranchId) ?? null : null),
    [branchNodes, selectedBranchId]
  );

  // Order Col-3 stock cards by connected branch index to minimize Bezier crossings
  const displayedStocks = useMemo<DisplayStockCard[]>(() => {
    if (selectedBranch) {
      const pool = selectedBranch.stock_pool ?? [];
      if (pool.length > 0) {
        return pool.map((s) => ({
          ...s,
          cardId: `pool_${selectedBranch.id}_${s.symbol}`,
          branchIds: [selectedBranch.id],
          parentIds: [selectedBranch.parent_id],
        }));
      }
      return stockNodes
        .filter((s) => s.branch_ids.includes(selectedBranch.id))
        .map((s) => ({ ...s, cardId: s.id, branchIds: s.branch_ids, parentIds: s.parent_ids }));
    }

    const branchOrder = new Map(branchNodes.map((b, idx) => [b.id, idx]));
    const roleRank: Record<string, number> = { ANCHOR: 0, CATCHUP: 1, LURK: 2 };
    return [...stockNodes]
      .sort((a, b) => {
        const ai = Math.min(...a.branch_ids.map((id) => branchOrder.get(id) ?? 999));
        const bi = Math.min(...b.branch_ids.map((id) => branchOrder.get(id) ?? 999));
        if (ai !== bi) return ai - bi;
        return (roleRank[a.role_type] ?? 3) - (roleRank[b.role_type] ?? 3);
      })
      .map((s) => ({ ...s, cardId: s.id, branchIds: s.branch_ids, parentIds: s.parent_ids }));
  }, [selectedBranch, branchNodes, stockNodes]);

  const queueItemsForKLine = useMemo(
    () => displayedStocks.map((s) => ({ symbol: s.symbol, name: s.name, tag: s.role })),
    [displayedStocks]
  );

  const computeCurves = useCallback(() => {
    const root = containerRef.current;
    if (!root) return;
    const rootRect = root.getBoundingClientRect();
    if (rootRect.width <= 0 || rootRect.height <= 0) return;

    const anchor = (id: string, side: "left" | "right"): { x: number; y: number } | null => {
      const el = nodeElMapRef.current.get(id);
      if (!el) return null;
      const r = el.getBoundingClientRect();
      if (r.width === 0 || r.height === 0) return null;
      return {
        x: (side === "right" ? r.right : r.left) - rootRect.left,
        y: r.top + r.height / 2 - rootRect.top,
      };
    };

    const next: CurveSegment[] = [];
    for (const br of branchNodes) {
      const pPt = anchor(br.parent_id, "right");
      const bPt = anchor(br.id, "left");
      if (!pPt || !bPt) continue;
      const dx = Math.max(24, (bPt.x - pPt.x) * 0.52);
      const st = stageAccent(br.stage_key);
      next.push({
        key: `pb_${br.parent_id}_${br.id}`,
        d: `M ${pPt.x.toFixed(1)},${pPt.y.toFixed(1)} C ${(pPt.x + dx).toFixed(1)},${pPt.y.toFixed(1)} ${(bPt.x - dx).toFixed(1)},${bPt.y.toFixed(1)} ${bPt.x.toFixed(1)},${bPt.y.toFixed(1)}`,
        x1: pPt.x,
        y1: pPt.y,
        x2: bPt.x,
        y2: bPt.y,
        stroke: st.stroke,
        dashed: st.dashed,
        width: 1.6 + Math.min(1.4, safeNum(br.purity_pct, 40) / 70),
        fromId: br.parent_id,
        toId: br.id,
        branchId: br.id,
        parentId: br.parent_id,
      });
    }

    if (selectedBranch) {
      const bPt = anchor(selectedBranch.id, "right");
      if (bPt) {
        for (const stk of displayedStocks) {
          const sPt = anchor(stk.cardId, "left");
          if (!sPt) continue;
          const dx = Math.max(24, (sPt.x - bPt.x) * 0.52);
          const rs = roleBadgeStyle(stk.role_type);
          next.push({
            key: `bs_${selectedBranch.id}_${stk.cardId}`,
            d: `M ${bPt.x.toFixed(1)},${bPt.y.toFixed(1)} C ${(bPt.x + dx).toFixed(1)},${bPt.y.toFixed(1)} ${(sPt.x - dx).toFixed(1)},${sPt.y.toFixed(1)} ${sPt.x.toFixed(1)},${sPt.y.toFixed(1)}`,
            x1: bPt.x,
            y1: bPt.y,
            x2: sPt.x,
            y2: sPt.y,
            stroke: rs.stroke,
            dashed: rs.dashed,
            width: stk.role_type === "ANCHOR" ? 2.1 : 1.65,
            fromId: selectedBranch.id,
            toId: stk.cardId,
            branchId: selectedBranch.id,
            parentId: selectedBranch.parent_id,
            stockId: stk.cardId,
          });
        }
      }
    } else {
      const seenPair = new Set<string>();
      for (const lnk of links) {
        const pairKey = `${lnk.branch_id}__${lnk.stock_id}`;
        if (seenPair.has(pairKey)) continue;
        seenPair.add(pairKey);
        const bPt = anchor(lnk.branch_id, "right");
        const sPt = anchor(lnk.stock_id, "left");
        if (!bPt || !sPt) continue;
        const dx = Math.max(24, (sPt.x - bPt.x) * 0.52);
        const rs = roleBadgeStyle(lnk.role_type);
        next.push({
          key: `bs_${pairKey}`,
          d: `M ${bPt.x.toFixed(1)},${bPt.y.toFixed(1)} C ${(bPt.x + dx).toFixed(1)},${bPt.y.toFixed(1)} ${(sPt.x - dx).toFixed(1)},${sPt.y.toFixed(1)} ${sPt.x.toFixed(1)},${sPt.y.toFixed(1)}`,
          x1: bPt.x,
          y1: bPt.y,
          x2: sPt.x,
          y2: sPt.y,
          stroke: rs.stroke,
          dashed: rs.dashed,
          width: lnk.role_type === "ANCHOR" ? 2.0 : 1.55,
          fromId: lnk.branch_id,
          toId: lnk.stock_id,
          branchId: lnk.branch_id,
          parentId: lnk.parent_id,
          stockId: lnk.stock_id,
        });
      }
    }

    setSvgSize({ w: Math.ceil(rootRect.width), h: Math.ceil(rootRect.height) });
    setCurves(next);
  }, [branchNodes, displayedStocks, links, selectedBranch]);

  useLayoutEffect(() => {
    computeCurves();
    const raf = window.requestAnimationFrame(computeCurves);
    const el = containerRef.current;
    const ro = typeof ResizeObserver !== "undefined" ? new ResizeObserver(() => computeCurves()) : null;
    if (ro && el) ro.observe(el);
    window.addEventListener("resize", computeCurves);
    return () => {
      window.cancelAnimationFrame(raf);
      ro?.disconnect();
      window.removeEventListener("resize", computeCurves);
    };
  }, [computeCurves, parentNodes.length, singleParentMode, lensKey]);

  const focusState = useMemo(() => {
    const activeId = hoverNodeId ?? selectedBranch?.id ?? null;
    if (!activeId) return null;
    const nodes = new Set<string>([activeId]);
    const activeCurves = new Set<string>();
    for (const c of curves) {
      if (
        c.fromId === activeId ||
        c.toId === activeId ||
        c.branchId === activeId ||
        c.parentId === activeId ||
        c.stockId === activeId
      ) {
        activeCurves.add(c.key);
        nodes.add(c.fromId);
        nodes.add(c.toId);
        nodes.add(c.parentId);
        nodes.add(c.branchId);
        if (c.stockId) nodes.add(c.stockId);
      }
    }
    if (hoverNodeId) {
      const stk = displayedStocks.find((s) => s.cardId === hoverNodeId);
      if (stk) {
        for (const bid of stk.branchIds) {
          nodes.add(bid);
          for (const c of curves) {
            if (c.branchId === bid && !c.stockId) {
              activeCurves.add(c.key);
              nodes.add(c.parentId);
            }
          }
        }
      }
    }
    return { nodes, activeCurves };
  }, [hoverNodeId, selectedBranch, curves, displayedStocks]);

  return (
    <div className="min-h-0 flex-1 overflow-auto px-3.5 py-3">
      <div ref={containerRef} className="relative mx-auto min-w-[760px] max-w-[1440px]">
        {svgSize.w > 0 && svgSize.h > 0 && (
          <svg
            width={svgSize.w}
            height={svgSize.h}
            viewBox={`0 0 ${svgSize.w} ${svgSize.h}`}
            className="pointer-events-none absolute inset-0 z-0 overflow-visible"
            aria-hidden="true"
          >
            {curves.map((c) => {
              const highlighted = focusState ? focusState.activeCurves.has(c.key) : false;
              const dimmed = focusState ? !highlighted : false;
              return (
                <g key={c.key}>
                  <path
                    d={c.d}
                    fill="none"
                    stroke={c.stroke}
                    strokeWidth={highlighted ? c.width + 0.9 : c.width}
                    strokeDasharray={c.dashed ? "5 4" : undefined}
                    strokeLinecap="round"
                    opacity={dimmed ? 0.08 : highlighted ? 0.92 : 0.42}
                    className="transition-opacity duration-150"
                  />
                  {highlighted && (
                    <>
                      <circle cx={c.x1} cy={c.y1} r={3} fill={c.stroke} opacity={0.95} />
                      <circle cx={c.x2} cy={c.y2} r={3} fill={c.stroke} opacity={0.95} />
                    </>
                  )}
                </g>
              );
            })}
          </svg>
        )}

        <div className="relative z-10 grid grid-cols-[minmax(195px,1.02fr)_minmax(265px,1.38fr)_minmax(300px,1.65fr)] items-start gap-x-9">
          {/* COLUMN 1: Parent Mainline(s) */}
          <div className="space-y-2.5">
            <div className="flex items-center justify-between px-1 text-[11px] font-bold text-ink2">
              <span className="flex items-center gap-1.5 text-ink1">
                <Flame className="h-3.5 w-3.5 text-up" />
                1. 持续发酵母主线
              </span>
              <span className="font-mono-num text-[10px]">
                {singleParentMode ? "聚焦单主线" : `${parentNodes.length} 条主线`}
              </span>
            </div>
            {parentNodes.map((p) => (
              <DiffusionParentCard
                key={p.id}
                parent={p}
                branchCount={branchNodes.filter((b) => b.parent_id === p.id).length}
                singleParentMode={singleParentMode}
                lensDesc={lensDesc}
                dimmed={Boolean(focusState && !focusState.nodes.has(p.id))}
                registerNode={registerNode}
                onFocusParent={onFocusParent}
                onHover={handleHover}
              />
            ))}
          </div>

          {/* COLUMN 2: Sub-Segment Diffusion Branches */}
          <div className="space-y-2.5">
            <div className="flex items-center justify-between px-1 text-[11px] font-bold text-ink2">
              <span className="flex items-center gap-1.5 text-ink1">
                <Layers className="h-3.5 w-3.5 text-gold" />
                2. 细分扩散分支
              </span>
              <span className="text-[10px]">点击卡片锁定展开候选池</span>
            </div>
            {branchNodes.map((b) => (
              <DiffusionBranchCard
                key={b.id}
                branch={b}
                poolCount={
                  (b.stock_pool ?? []).length || stockNodes.filter((s) => s.branch_ids.includes(b.id)).length
                }
                isLocked={selectedBranch?.id === b.id}
                dimmed={Boolean(focusState && !focusState.nodes.has(b.id))}
                registerNode={registerNode}
                onToggleLock={() => onSelectBranch(selectedBranch?.id === b.id ? null : b.id)}
                onHover={handleHover}
              />
            ))}
          </div>

          {/* COLUMN 3: Verified 5-Day Low-Position Stock Cards */}
          <div className="space-y-2">
            {selectedBranch ? (
              <div className="flex items-center justify-between gap-2 rounded-lg border border-gold/45 bg-gold/10 px-2.5 py-1.5">
                <div className="flex min-w-0 items-center gap-1.5 text-[11px] font-bold text-gold">
                  <Target className="h-3.5 w-3.5 shrink-0" />
                  <span className="truncate">
                    「{selectedBranch.label}」完整候选池（{displayedStocks.length} 只）
                  </span>
                </div>
                <button
                  type="button"
                  onClick={() => onSelectBranch(null)}
                  className="flex shrink-0 items-center gap-0.5 rounded bg-panel px-2 py-0.5 text-[10px] font-semibold text-ink1 hover:text-optic"
                >
                  <ArrowLeft className="h-3 w-3" />
                  返回总览
                </button>
              </div>
            ) : (
              <div className="flex items-center justify-between px-1 text-[11px] font-bold text-ink2">
                <span className="flex items-center gap-1.5 text-ink1">
                  <Radar className="h-3.5 w-3.5 text-optic" />
                  3. 5日位阶验真标的（{displayedStocks.length}）
                </span>
                <span className="text-[10px]">点票看K线 · 右侧一键 +计划</span>
              </div>
            )}

            {displayedStocks.map((stk) => (
              <DiffusionStockCard
                key={stk.cardId}
                stock={stk}
                inPlan={sopPicks.includes(stk.symbol)}
                dimmed={Boolean(focusState && !focusState.nodes.has(stk.cardId))}
                registerNode={registerNode}
                onClickStock={() => onSelectStock(stk.symbol, queueItemsForKLine)}
                onAddToPlan={() => onAddToPlan(stk.symbol, stk.name)}
                onHover={handleHover}
              />
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
