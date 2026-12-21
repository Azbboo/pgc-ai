"use client";

import { isLightTheme } from "@/lib/themeRegistry";
import { useId, useMemo, useRef, useState } from "react";
import * as Dialog from "@/components/shared/ControlledDialog";
import { Compass, Download, Maximize2, X } from "lucide-react";
import { fmtPct } from "@/lib/formatters";
import { exportSvgElementToPng } from "@/lib/svgExport";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { OpticTheme, ThemeRadarItem } from "@/types/terminal";
import { buildThemeQuadrantLayout, buildThemeQuadrantPalette } from "./themeQuadrantLayout";
import { ThemeQuadrantSvg } from "./ThemeQuadrantSvg";

interface ThemeQuadrantChartProps {
  themes: ThemeRadarItem[];
  selectedSym: string;
  opticTheme: OpticTheme;
  onSelectTheme: (themeSymbol: string) => void;
}

/** Luminous Optical Star Map for Theme Wind-Mouths (题材异动 · 主线象限星图). */
export function ThemeQuadrantChart({
  themes,
  selectedSym,
  opticTheme,
  onSelectTheme,
}: ThemeQuadrantChartProps) {
  const uid = useId().replace(/:/g, "");
  const pushToast = useTerminalStore((s) => s.pushToast);
  const colorScheme = useTerminalStore((s) => s.colorScheme);

  const [yMetric, setYMetric] = useState<"net" | "pct">("net");
  const [hoverTarget, setHoverTarget] = useState<ThemeRadarItem | null>(null);
  const [fullscreen, setFullscreen] = useState(false);
  const [exporting, setExporting] = useState(false);

  const svgRef = useRef<SVGSVGElement | null>(null);
  const fullSvgRef = useRef<SVGSVGElement | null>(null);
  const isLight = isLightTheme(opticTheme);

  const pal = useMemo(() => buildThemeQuadrantPalette(opticTheme, colorScheme), [opticTheme, colorScheme]);
  const sample = useMemo(() => themes.slice(0, 24), [themes]);

  const layout = useMemo(
    () => buildThemeQuadrantLayout({ sample, yMetric, selectedSym, isLarge: false }),
    [sample, yMetric, selectedSym]
  );
  const fullLayout = useMemo(
    () => (fullscreen ? buildThemeQuadrantLayout({ sample, yMetric, selectedSym, isLarge: true }) : null),
    [fullscreen, sample, yMetric, selectedSym]
  );

  const hovered = layout.nodes.find(({ t }) => t.theme_symbol === hoverTarget?.theme_symbol)?.t ?? null;
  const active =
    hovered ?? layout.nodes.find(({ t }) => t.theme_symbol === selectedSym)?.t ?? layout.nodes[0]?.t ?? null;

  const handleExportPng = async () => {
    const svgEl = fullscreen ? fullSvgRef.current : svgRef.current;
    if (!svgEl || exporting) return;
    setExporting(true);
    try {
      await exportSvgElementToPng({
        svgEl,
        fallbackW: 840,
        fallbackH: 228,
        headerH: 48,
        bgFill: pal.bgEnd,
        title: "PGC 全市场主线象限星图",
        titleColor: pal.ink,
        subtitle: `横轴：近5日持续度 ｜ 纵轴：${yMetric === "net" ? "今日主力净额(亿)" : "今日涨幅(%)"} ｜ 气泡大小：涨停家数`,
        subtitleColor: pal.gold,
        filename: "PGC_主线象限星图.png",
        errorLabel: "星图导出失败",
      });
      pushToast({ title: "已导出高清主线象限星图", tone: "success" });
    } catch (err) {
      pushToast({ title: "导出失败", description: String(err), tone: "danger" });
    } finally {
      setExporting(false);
    }
  };

  if (sample.length === 0) {
    return <div className="flex h-full items-center justify-center text-xs text-ink2">暂无题材象限数据</div>;
  }

  return (
    <div className="flex h-full flex-col overflow-hidden">
      <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2 text-[11px]">
        <div className="flex flex-wrap items-center gap-2 text-ink2">
          {active && (
            <>
              <span className="font-bold text-ink1">{active.theme_name}</span>
              <span className="rounded-subtle border border-up/40 bg-up/10 px-1.5 py-0.5 text-[11px] font-semibold text-up">
                {active.quadrant_tag || "活跃题材"}
              </span>
              <span className="font-mono-num">
                5日{" "}
                <b className={(active.cum_5d_pct ?? 0) >= 0 ? "text-up" : "text-down"}>
                  {fmtPct(active.cum_5d_pct)}
                </b>
              </span>
              <span className="font-mono-num">
                今日{" "}
                <b
                  className={
                    active.pct_chg == null ? "text-ink2" : active.pct_chg >= 0 ? "text-up" : "text-down"
                  }
                >
                  {fmtPct(active.pct_chg)}
                </b>
              </span>
              <span className="font-mono-num">
                净流{" "}
                <b
                  className={
                    active.main_net_yi == null
                      ? "text-ink2"
                      : active.main_net_yi >= 0
                        ? "text-up"
                        : "text-down"
                  }
                >
                  {active.main_net_yi == null
                    ? "—"
                    : (active.main_net_yi > 0 ? "+" : "") + active.main_net_yi.toFixed(1) + "亿"}
                </b>
              </span>
              <span className="font-mono-num font-bold text-gold">{active.zt_count}涨停</span>
            </>
          )}
        </div>

        <div className="flex items-center gap-1.5 text-[10px]">
          <div role="group" aria-label="纵轴" className="flex items-center gap-0.5 rounded-subtle border border-hairline bg-rail p-0.5">
            <button
              type="button"
              aria-pressed={yMetric === "net"}
              onClick={() => setYMetric("net")}
              className={`rounded-subtle px-1.5 py-0.5 font-medium ${
                yMetric === "net" ? "bg-panel font-semibold text-ink1" : "text-ink2 hover:text-ink1"
              }`}
            >
              资金净流
            </button>
            <button
              type="button"
              aria-pressed={yMetric === "pct"}
              onClick={() => setYMetric("pct")}
              className={`rounded-subtle px-1.5 py-0.5 font-medium ${
                yMetric === "pct" ? "bg-panel font-semibold text-ink1" : "text-ink2 hover:text-ink1"
              }`}
            >
              今日涨幅
            </button>
          </div>

          <button
            type="button"
            onClick={() => setFullscreen(true)}
            title="全屏放大主线象限星图"
            className="flex items-center gap-0.5 rounded-subtle border border-hairline bg-panel px-1.5 py-0.5 text-ink2 transition-colors hover:border-optic/60 hover:text-ink1"
          >
            <Maximize2 className="h-3 w-3" />
          </button>

          <button
            type="button"
            disabled={exporting || !layout.nodes.length}
            onClick={handleExportPng}
            title="导出 2 倍高清 PNG 星图"
            className="flex items-center gap-0.5 rounded-subtle border border-hairline bg-panel px-1.5 py-0.5 text-ink2 transition-colors hover:border-gold/60 hover:text-gold disabled:opacity-40"
          >
            <Download className="h-3 w-3" />
          </button>
        </div>
      </div>

      <div className="min-h-0 flex-1">
        {!layout.nodes.length ? (
          <div className="grid h-full place-items-center text-xs text-ink2">
            {yMetric === "net" ? "五日涨幅、净流入或涨停家数待补，可切换涨幅查看" : "五日涨幅或涨停家数待补"}
          </div>
        ) : (
          <ThemeQuadrantSvg
            layout={layout}
            pal={pal}
            isLight={isLight}
            yMetric={yMetric}
            selectedSym={selectedSym}
            active={active}
            hovered={hovered}
            idPrefix={`${uid}-main`}
            svgRef={svgRef}
            onHover={setHoverTarget}
            onSelectTheme={onSelectTheme}
          />
        )}
      </div>

      <Dialog.Root open={fullscreen} onOpenChange={setFullscreen}>
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 z-50 bg-black/75 backdrop-blur-sm" />
          <Dialog.Content
            aria-describedby={undefined}
            className="bg-panel pgc-pop-in fixed inset-4 z-50 mx-auto flex max-w-[1320px] flex-col overflow-hidden rounded-card border border-line-strong shadow-lg outline-none"
          >
            <div className="flex items-center justify-between border-b border-hairline bg-panel px-4 py-2.5">
              <Dialog.Title className="flex items-center gap-2 text-sm font-bold text-ink1">
                <Compass className="h-4 w-4 text-up" />
                全市场主线象限星图（点击任意星辰锁定成分股阵型）
              </Dialog.Title>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={exporting || !layout.nodes.length}
                  onClick={handleExportPng}
                  className="flex items-center gap-1 rounded-subtle bg-gold px-2.5 py-1 text-xs font-bold text-[var(--gold-ink)] hover:brightness-105"
                >
                  <Download className="h-3.5 w-3.5" />
                  导出高清图
                </button>
                <Dialog.Close className="rounded-subtle border border-hairline p-1 text-ink2 hover:bg-subtle hover:text-ink1">
                  <X className="h-4 w-4" />
                </Dialog.Close>
              </div>
            </div>
            <div className="min-h-0 flex-1 overflow-auto p-4">
              {fullLayout && (
                <div className="h-full min-h-[480px]">
                  <ThemeQuadrantSvg
                    layout={fullLayout}
                    pal={pal}
                    isLight={isLight}
                    yMetric={yMetric}
                    selectedSym={selectedSym}
                    active={active}
                    hovered={hovered}
                    idPrefix={`${uid}-full`}
                    svgRef={fullSvgRef}
                    onHover={setHoverTarget}
                    onSelectTheme={onSelectTheme}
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
