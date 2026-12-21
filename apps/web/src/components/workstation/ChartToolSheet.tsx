"use client";

import * as Dialog from "@radix-ui/react-dialog";
import { Columns2, Ellipsis, Grid2x2, Square, X } from "lucide-react";
import { useState, type ReactNode } from "react";
import { useTerminalStore } from "@/stores/useTerminalStore";
import styles from "./ChartDesk.module.css";
import sheet from "./ChartToolSheet.module.css";

const LAYOUTS = [
  ["single", "单图", Square],
  ["dual", "双图对比", Columns2],
  ["quad", "四宫格", Grid2x2],
] as const;

export function ChartLayouts({ inSheet = false }: { inSheet?: boolean }) {
  const layout = useTerminalStore((s) => s.chartLayoutMode);
  const setLayout = useTerminalStore((s) => s.setChartLayoutMode);
  return (
    <div className={inSheet ? sheet.layoutChoices : styles.mode} role="group" aria-label="图表布局">
      {LAYOUTS.map(([key, label, Icon]) => (
        <button
          key={key}
          type="button"
          className="desk-button"
          aria-label={label}
          title={label}
          onClick={() => setLayout(key)}
          aria-pressed={layout === key}
        >
          <Icon size={inSheet ? 18 : 14} aria-hidden />
          {inSheet && label}
        </button>
      ))}
    </div>
  );
}

export function ChartToolSheet({ children }: { children?: ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <Dialog.Root open={open} onOpenChange={setOpen}>
      <Dialog.Trigger aria-label="更多图表工具" className={`desk-button ${styles.sheetButton}`}>
        <Ellipsis size={17} aria-hidden />
        更多
      </Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-40 bg-black/40 backdrop-blur-sm" />
        <Dialog.Content className="pgc-pop-in pgc-watch-sheet fixed inset-x-0 bottom-0 z-40 mx-auto max-h-[86dvh] max-w-lg overflow-auto rounded-t-card bg-panel p-4 text-sm text-ink1 shadow-2xl">
          <header className="flex items-center justify-between">
            <Dialog.Title className="font-semibold">图表工具</Dialog.Title>
            <Dialog.Close aria-label="关闭图表工具" className="desk-button !size-11">
              <X size={17} />
            </Dialog.Close>
          </header>
          <Dialog.Description className="sr-only">
            切换图表布局，或选择当前图表的分析工具。
          </Dialog.Description>
          <div
            className={sheet.sheetControls}
            onClick={(event) => {
              if ((event.target as Element).closest("button:enabled")) setOpen(false);
            }}
          >
            <ChartLayouts inSheet />
            {children && <div className={sheet.sheetActions}>{children}</div>}
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
