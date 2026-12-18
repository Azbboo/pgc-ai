"use client";

import { isLightTheme } from "@/lib/themeRegistry";
import { useId, useMemo, useRef, useState } from "react";
import * as Dialog from "@/components/shared/ControlledDialog";
import { Download, Filter, Maximize2, Plus, Sparkles, X } from "lucide-react";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import { exportSvgElementToPng } from "@/lib/svgExport";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { OpticTheme, StrategyArenaPickItem, StrategyQuadrantSpec } from "@/types/terminal";
import {
  buildScreenerQuadrantLayout,
  buildScreenerQuadrantPalette,
} from "./screenerQuadrantLayout";
import { ScreenerQuadrantSvg } from "./ScreenerQuadrantSvg";

interface ScreenerQuadrantChartProps {
  items: StrategyArenaPickItem[];
  quadrant: StrategyQuadrantSpec;
  strategyName: string;
  opticTheme: OpticTheme;
  inPoolSet: Set<string>;
  tall?: boolean;
  onSelectStock: (symbol: string) => void;
  onAddBattlePlan: (symbol: string) => void;
}

/** Precision Optical-Darkroom Strategic Quadrant Bubble Map (选股战略象限图). */
export function ScreenerQuadrantChart({
  items,
  quadrant,
  strategyName,
  opticTheme,
  inPoolSet,
  tall = false,
  onSelectStock,
  onAddBattlePlan,
}: ScreenerQuadrantChartProps) {
  const uid = useId().replace(/:/g, "");
  const openStockContextMenu = useTerminalStore((s) => s.openStockContextMenu);
  const pushToast = useTerminalStore((s) => s.pushToast);
  const colorScheme = useTerminalStore((s) => s.colorScheme);

  const [hovered, setHovered] = useState<StrategyArenaPickItem | null>(null);
  const [density, setDensity] = useState<"top16" | "all">("top16");
  const [sweetOnly, setSweetOnly] = useState(false);
  const [fullscreen, setFullscreen] = useState(false);
  const [exporting, setExporting] = useState(false);

  const svgRef = useRef<SVGSVGElement | null>(null);
  const fullSvgRef = useRef<SVGSVGElement | null>(null);
  const isLight = isLightTheme(opticTheme);

  const sweetCount = useMemo(() => items.filter((i) => i.quadrant.sweet).length, [items]);
  const visibleItems = useMemo(() => {
    const base = sweetOnly ? items.filter((i) => i.quadrant.sweet) : items;
    return density === "top16" ? base.slice(0, 16) : base.slice(0, 36);
  }, [items, density, sweetOnly]);

  const pal = useMemo(() => buildScreenerQuadrantPalette(opticTheme, colorScheme), [opticTheme, colorScheme]);
  const chart = useMemo(
    () =>
      buildScreenerQuadrantLayout({
        visibleItems,
        allItems: items,
        quadrant,
        tall,
        isLarge: false,
      }),
    [visibleItems, items, quadrant, tall]
  );
  const fullChart = useMemo(
    () =>
      fullscreen
        ? buildScreenerQuadrantLayout({
            visibleItems,
            allItems: items,
            quadrant,
            tall,
            isLarge: true,
          })
        : null,
    [fullscreen, visibleItems, items, quadrant, tall]
  );

  const activeItem = visibleItems.find(item => item.symbol === hovered?.symbol) ?? visibleItems[0] ?? null;

  const handleExportPng = async () => {
    const svgEl = fullscreen ? fullSvgRef.current : svgRef.current;
    if (!svgEl || exporting) return;
    setExporting(true);
    try {
      await exportSvgElementToPng({
        svgEl,
        fallbackW: 880,
        fallbackH: 340,
        headerH: 54,
        bgFill: pal.bgEnd,
        title: `PGC ${strategyName} · 战略象限图`,
        titleColor: pal.ink,
        subtitle: `${quadrant.sweet_label}（共 ${sweetCount} 只命中）`,
        subtitleColor: pal.gold,
        filename: `PGC_${strategyName}_战略象限图.png`,
      });
      pushToast({ title: "已导出高清战略象限图", tone: "success" });
    } catch (err) {
      pushToast({ title: "导出失败", description: String(err), tone: "danger" });
    } finally {
      setExporting(false);
    }
  };

  if (items.length === 0) {
    return (
      <div className="flex h-56 items-center justify-center rounded-[var(--desk-round)] border border-dashed border-hairline bg-panel text-xs text-ink2">
        当前策略在今日行情下暂无命中标的，可切换其他策略或进入「战绩验真与策略进化」查看历史回测。
      </div>
    );
  }

  return (
    <div className="panel-card rounded-[var(--desk-round)] border border-hairline bg-panel flex flex-col overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline bg-subtle/40 px-3 py-2 text-[11px]">
        <div className="flex flex-wrap items-center gap-2">
          <span className="flex items-center gap-1.5 font-bold text-ink1">
            <Sparkles className="h-3.5 w-3.5 text-gold" />
            {strategyName} · 战略象限图
          </span>
          <button
            type="button"
            onClick={() => setSweetOnly((v) => !v)}
            title="仅在图中显示落入当前区间的标的"
            className={`font-mono-num tabular-nums inline-flex items-center gap-1 rounded-[5px] border px-2 py-0.5 text-[10px] font-semibold transition-colors ${
              sweetOnly
                ? "border-gold bg-gold text-[var(--gold-ink)]"
                : "border-gold/50 bg-gold/12 text-gold hover:bg-gold/20"
            }`}
          >
            <Filter className="h-2.5 w-2.5" />
            {sweetOnly
              ? `已筛选黄金甜区 (${sweetCount})`
              : `${quadrant.sweet_label} (${sweetCount}只)`}
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-[10px] text-ink2">
          <span className="hidden items-center gap-1 sm:inline-flex">
            <svg viewBox="0 0 12 12" className="h-3 w-3 shrink-0" aria-hidden="true">
              <path d="M6 1 L11 6 L6 11 L1 6 Z" className="fill-up/20 stroke-up" strokeWidth="1.2" />
              <path d="M6 3.2 L8.8 6 L6 8.8 L3.2 6 Z" className="fill-up" />
            </svg>
            高分
          </span>
          <span className="hidden items-center gap-1 sm:inline-flex">
            <svg viewBox="0 0 12 12" className="h-3 w-3 shrink-0" aria-hidden="true">
              <circle cx="6" cy="6" r="4.6" className="fill-gold/20 stroke-gold" strokeWidth="1" />
              <circle cx="6" cy="6" r="2.4" className="fill-gold" />
            </svg>
            关注
          </span>
          <span className="hidden items-center gap-1 sm:inline-flex">
            <svg viewBox="0 0 12 12" className="h-3 w-3 shrink-0" aria-hidden="true">
              <circle cx="6" cy="6" r="4.2" className="fill-none stroke-optic" strokeWidth="1.5" />
              <circle cx="6" cy="6" r="1.3" className="fill-optic" />
            </svg>
            观察
          </span>

          {items.length > 16 && !sweetOnly && (
            <div className="flex items-center gap-0.5 rounded-[5px] border border-hairline bg-panel p-0.5 text-[10px]">
              <button
                type="button"
                onClick={() => setDensity("top16")}
                className={`rounded-[5px] px-1.5 py-0.5 font-medium ${
                  density === "top16"
                    ? "bg-optic font-bold text-[var(--control-ink)]"
                    : "text-ink2 hover:text-ink1"
                }`}
              >
                前16
              </button>
              <button
                type="button"
                onClick={() => setDensity("all")}
                className={`rounded-[5px] px-1.5 py-0.5 font-medium ${
                  density === "all"
                    ? "bg-optic font-bold text-[var(--control-ink)]"
                    : "text-ink2 hover:text-ink1"
                }`}
              >
                全部({Math.min(items.length, 36)})
              </button>
            </div>
          )}

          <button
            type="button"
            onClick={() => setFullscreen(true)}
            title="全屏放大精赏象限图"
            className="flex items-center gap-0.5 rounded-[5px] border border-hairline bg-panel px-1.5 py-0.5 text-ink2 transition-colors hover:border-optic/60 hover:text-ink1"
          >
            <Maximize2 className="h-3 w-3" />
            <span className="hidden md:inline">全屏</span>
          </button>

          <button
            type="button"
            disabled={exporting}
            onClick={handleExportPng}
            title="导出 2 倍高清 PNG 象限图"
            className="flex items-center gap-0.5 rounded-[5px] border border-hairline bg-panel px-1.5 py-0.5 text-ink2 transition-colors hover:border-gold/60 hover:text-gold disabled:opacity-40"
          >
            <Download className="h-3 w-3" />
            <span className="hidden md:inline">高清图</span>
          </button>
        </div>
      </div>

      <div className="relative w-full">
        {visibleItems.length === 0 ? (
          <div className="flex h-48 flex-col items-center justify-center gap-2 text-xs text-ink2">
            <span>今日暂无标的严格落入甜区，可取消筛选查看全部候选。</span>
            <button
              type="button"
              onClick={() => setSweetOnly(false)}
              className="rounded-[5px] bg-optic/15 px-2.5 py-1 text-[11px] font-semibold text-optic hover:bg-optic/25"
            >
              显示全部候选
            </button>
          </div>
        ) : (
          <ScreenerQuadrantSvg
            chart={chart}
            quadrant={quadrant}
            pal={pal}
            isLight={isLight}
            idPrefix={`${uid}-main`}
            svgRef={svgRef}
            activeItem={activeItem}
            hovered={hovered}
            inPoolSet={inPoolSet}
            onHover={setHovered}
            onSelectStock={onSelectStock}
            onContextMenu={openStockContextMenu}
          />
        )}
      </div>

      {activeItem && (
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-hairline bg-rail px-3 py-2 text-[11px]">
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-1.5">
              <span
                className={`rounded border px-1.5 py-0.5 text-[10px] font-bold ${
                  activeItem.grade === "S"
                    ? "border-up/45 bg-up/15 text-up"
                    : activeItem.grade === "A"
                    ? "border-gold/45 bg-gold/15 text-gold"
                    : "border-optic/45 bg-optic/15 text-optic"
                }`}
              >
                {activeItem.grade}级 · {activeItem.score.toFixed(0)}分
              </span>
              {activeItem.quadrant.sweet && (
                <span className="rounded border border-gold/45 bg-gold/12 px-1.5 py-0.5 text-[10px] font-bold text-gold">
                  ★ 甜区命中
                </span>
              )}
              <button
                type="button"
                onClick={() => onSelectStock(activeItem.symbol)}
                className="font-bold text-ink1 hover:text-optic"
              >
                {activeItem.name}
              </button>
              <span className="font-mono-num tabular-nums text-[10px] text-ink2">{activeItem.code}</span>
              <span className="font-mono-num tabular-nums font-bold text-ink1">{fmtPrice(activeItem.price)}</span>
              <span className={`font-mono-num tabular-nums font-bold ${activeItem.pct_chg >= 0 ? "text-up" : "text-down"}`}>
                {fmtPct(activeItem.pct_chg)}
              </span>
              <span className="rounded bg-subtle px-1.5 py-0.5 text-[10px] text-gold">
                {activeItem.signal_tag}
              </span>
            </div>
            <p className="mt-0.5 truncate text-[10.5px] text-ink2">{activeItem.reason_brief}</p>
          </div>
          <div className="flex shrink-0 items-center gap-1.5">
            <button
              type="button"
              onClick={() => onSelectStock(activeItem.symbol)}
              className="rounded-[5px] border border-hairline bg-panel px-2.5 py-1 text-[10.5px] font-medium text-ink1 hover:border-optic"
            >
              看K线
            </button>
            <button
              type="button"
              onClick={() => onAddBattlePlan(activeItem.symbol)}
              className="flex items-center gap-0.5 rounded-[5px] bg-optic px-2.5 py-1 text-[10.5px] font-bold text-[var(--control-ink)] hover:opacity-90"
            >
              <Plus className="h-3 w-3" />
              {inPoolSet.has(activeItem.symbol) ? "已在待买预案" : "加入待买预案"}
            </button>
          </div>
        </div>
      )}

      <Dialog.Root open={fullscreen} onOpenChange={setFullscreen}>
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 z-50 bg-black/75 backdrop-blur-sm" />
          <Dialog.Content
            aria-describedby={undefined}
            className="glass-surface pgc-pop-in fixed inset-4 z-50 mx-auto flex max-w-[1320px] flex-col overflow-hidden rounded-[var(--desk-round)] border border-line-strong shadow-2xl outline-none"
          >
            <div className="flex items-center justify-between border-b border-hairline bg-panel px-4 py-2.5">
              <Dialog.Title className="flex items-center gap-2 text-sm font-bold text-ink1">
                <Sparkles className="h-4 w-4 text-gold" />
                {strategyName} · 全屏战略象限图
                <span className="rounded border border-gold/45 bg-gold/12 px-2 py-0.5 text-[11px] font-semibold text-gold">
                  {quadrant.sweet_label}
                </span>
              </Dialog.Title>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={exporting}
                  onClick={handleExportPng}
                  className="flex items-center gap-1 rounded-[5px] bg-gold px-2.5 py-1 text-xs font-bold text-[var(--gold-ink)] hover:brightness-105"
                >
                  <Download className="h-3.5 w-3.5" />
                  导出高清图
                </button>
                <Dialog.Close className="rounded-[5px] border border-hairline p-1 text-ink2 hover:bg-subtle hover:text-ink1">
                  <X className="h-4 w-4" />
                </Dialog.Close>
              </div>
            </div>
            <div className="min-h-0 flex-1 overflow-auto p-4">
              {fullChart && (
                <div className="overflow-hidden rounded-[var(--desk-round)] border border-hairline bg-panel">
                  <ScreenerQuadrantSvg
                    chart={fullChart}
                    quadrant={quadrant}
                    pal={pal}
                    isLight={isLight}
                    idPrefix={`${uid}-full`}
                    svgRef={fullSvgRef}
                    activeItem={activeItem}
                    hovered={hovered}
                    inPoolSet={inPoolSet}
                    onHover={setHovered}
                    onSelectStock={onSelectStock}
                    onContextMenu={openStockContextMenu}
                  />
                </div>
              )}
            </div>
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
    </div>
  );
}
