"use client";

import { getThemeColors } from "@/lib/themeColors";
import { useRef, useState } from "react";
import * as Dialog from "@/components/shared/ControlledDialog";
import { Download, Maximize2, X } from "lucide-react";
import { exportSvgToPng } from "@/lib/svgExport";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { EchelonResponse, OpticTheme } from "@/types/terminal";
import { CapitalSankeyCanvas } from "./CapitalSankeyCanvas";

interface Props {
  sankey: EchelonResponse["sankey"];
  opticTheme: OpticTheme;
  onSelectSymbol: (symbol: string) => void;
}

/** Optical Darkroom 3-Level Capital Siphon Flow Chart (Sources -> Mainline Themes -> Core Stocks). */
export function CapitalSankeyChart({ sankey, opticTheme, onSelectSymbol }: Props) {
  const [expanded, setExpanded] = useState(false);
  const inlineSvgRef = useRef<SVGSVGElement | null>(null);
  const modalSvgRef = useRef<SVGSVGElement | null>(null);
  const pushToast = useTerminalStore((s) => s.pushToast);

  const handleExport = async (svgEl: SVGSVGElement | null) => {
    const bg = getThemeColors(opticTheme).bgApp;
    const ok = await exportSvgToPng(
      svgEl,
      `PGC-AI-主力资金流向-${new Date().toISOString().slice(0, 10)}.png`,
      bg
    );
    pushToast(
      ok
        ? { title: "已导出高清资金流向图", tone: "success" }
        : { title: "导出失败，请稍后重试", tone: "warn" }
    );
  };

  return (
    <div className="relative">
      <div className="mb-1.5 flex items-center justify-between gap-2 text-[11px] text-ink2">
        <span>悬停链路看资金占比 · 右键股票呼出快捷菜单</span>
        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={() => handleExport(inlineSvgRef.current)}
            className="inline-flex items-center gap-1 rounded-subtle border border-hairline bg-subtle/60 px-1.5 py-0.5 text-[10px] text-ink2 transition-colors hover:border-optic/50 hover:text-ink1"
            title="导出高清图片"
          >
            <Download className="h-3 w-3" />
            存图
          </button>
          <button
            type="button"
            onClick={() => setExpanded(true)}
            className="inline-flex items-center gap-1 rounded-subtle border border-hairline bg-subtle/60 px-1.5 py-0.5 text-[10px] text-ink2 transition-colors hover:border-optic/50 hover:text-ink1"
            title="全屏放大查看"
          >
            <Maximize2 className="h-3 w-3" />
            放大
          </button>
        </div>
      </div>

      <CapitalSankeyCanvas
        sankey={sankey}
        opticTheme={opticTheme}
        height={310}
        onSelectSymbol={onSelectSymbol}
        svgOutRef={inlineSvgRef}
      />

      <Dialog.Root open={expanded} onOpenChange={setExpanded}>
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 z-50 bg-black/70 backdrop-blur-sm" />
          <Dialog.Content className="pgc-pop-in glass-surface fixed left-1/2 top-1/2 z-50 w-[min(1080px,95vw)] -translate-x-1/2 -translate-y-1/2 rounded-card border border-line-strong p-4 shadow-2xl">
            <div className="mb-3 flex items-center justify-between gap-2 border-b border-hairline pb-2.5">
              <div>
                <Dialog.Title className="text-sm font-bold text-ink1">
                  主力资金流向全景图（资金来源 ➔ 核心主线 ➔ 前排龙头）
                </Dialog.Title>
                <Dialog.Description className="text-[11px] text-ink2">
                  点击右侧龙头直达 K 线看盘，右键可直接加入自选、对比或进入盲盘训练
                </Dialog.Description>
              </div>
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => handleExport(modalSvgRef.current)}
                  className="inline-flex items-center gap-1 rounded-subtle border border-hairline bg-subtle px-2.5 py-1 text-xs text-ink1 hover:border-optic/60"
                >
                  <Download className="h-3.5 w-3.5 text-optic" />
                  导出 2x 高清图
                </button>
                <Dialog.Close asChild>
                  <button
                    type="button"
                    aria-label="关闭放大视图"
                    className="rounded-subtle p-1.5 text-ink2 hover:bg-subtle hover:text-ink1"
                  >
                    <X className="h-4 w-4" />
                  </button>
                </Dialog.Close>
              </div>
            </div>
            <CapitalSankeyCanvas
              sankey={sankey}
              opticTheme={opticTheme}
              height={470}
              onSelectSymbol={(sym) => {
                setExpanded(false);
                onSelectSymbol(sym);
              }}
              svgOutRef={modalSvgRef}
            />
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
    </div>
  );
}
