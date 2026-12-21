"use client";

import * as Dialog from "@radix-ui/react-dialog";
import { ArrowDown, ArrowUp, Check, SlidersHorizontal, X } from "lucide-react";
import { useState } from "react";
import { allMetrics, baseMetrics, type Metric } from "@/lib/usChainLayout";
import { getOptionTermEntry } from "@/lib/usOptionsGlossary";
import { useTerminalStore } from "@/stores/useTerminalStore";

const schemes: Record<string, Metric[]> = {
  精简: baseMetrics,
  流动性: ["Bid", "Ask", "Spread", "Vol", "OI"],
  敏感度: ["Mid", "IV", "Delta", "Gamma", "Theta", "Vega"],
  全指标: allMetrics,
};
const action =
  "grid size-8 place-items-center rounded-subtle text-ink2 enabled:hover:bg-subtle enabled:hover:text-optic disabled:opacity-25";

export function ChainColumns() {
  const metrics = useTerminalStore((s) => s.usChainMetrics);
  const apply = useTerminalStore((s) => s.setUsChainLayout);
  const [open, setOpen] = useState(false);
  const [chosen, setChosen] = useState(metrics);
  const shift = (i: number, d: number) => {
    const next = chosen.slice();
    next.splice(i + d, 0, ...next.splice(i, 1));
    setChosen(next);
  };
  return (
    <Dialog.Root
      open={open}
      onOpenChange={(v) => {
        if (v) setChosen(metrics);
        setOpen(v);
      }}
    >
      <Dialog.Trigger
        className="inline-flex h-8 items-center gap-1.5 rounded-subtle bg-subtle px-2 text-ink1 hover:text-optic"
        aria-label="配置合约列"
      >
        <SlidersHorizontal size={14} />列 <b className="font-mono-num text-optic">{metrics.length}</b>
      </Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-[80] bg-black/55 backdrop-blur-sm" />
        <Dialog.Content className="fixed left-1/2 top-1/2 z-[81] flex max-h-[88dvh] w-[94vw] max-w-xl -translate-x-1/2 -translate-y-1/2 flex-col gap-3 overflow-hidden rounded-card bg-panel p-4 text-xs shadow-2xl">
          <Dialog.Title className="flex items-center justify-between text-base font-semibold">
            合约列{" "}
            <Dialog.Close aria-label="关闭合约列" className={action}>
              <X size={16} />
            </Dialog.Close>
          </Dialog.Title>
          <Dialog.Description className="text-ink2">
            从行权价向两边依次排列。左右对称，至少保留一列。
          </Dialog.Description>
          <div className="flex flex-wrap gap-1">
            {Object.entries(schemes).map(([label, items]) => (
              <button
                key={label}
                type="button"
                aria-pressed={chosen.join() === items.join()}
                className="h-8 rounded-subtle bg-subtle px-2 aria-pressed:text-optic"
                onClick={() => setChosen(items)}
              >
                {label}
              </button>
            ))}
          </div>
          <div className="grid min-h-0 grid-cols-[minmax(90px,2fr)_minmax(155px,3fr)] gap-2 overflow-hidden">
            <div className="overflow-y-auto rounded-subtle bg-rail p-1.5">
              {allMetrics.map((m) => {
                const has = chosen.includes(m);
                const def = getOptionTermEntry(m);
                return (
                  <button
                    key={m}
                    className="flex min-h-9 w-full items-center gap-1.5 rounded-subtle px-1 text-left text-ink2 hover:bg-subtle aria-pressed:text-optic"
                    aria-pressed={has}
                    title={def?.summary}
                    disabled={has && chosen.length === 1}
                    onClick={() => setChosen(has ? chosen.filter((x) => x !== m) : [...chosen, m])}
                  >
                    <span className="grid size-4 shrink-0 place-items-center rounded-subtle bg-panel">
                      {has && <Check size={12} />}
                    </span>
                    <span>
                      {m} <span className="block text-[11px] text-ink2 sm:inline">{def?.cnTitle}</span>
                    </span>
                  </button>
                );
              })}
            </div>
            <ol className="overflow-y-auto p-0.5" aria-label="已选指标">
              {chosen.map((m, i) => (
                <li key={m} className="mb-1 flex min-h-9 items-center rounded-subtle bg-rail px-1">
                  <span className="font-mono-num mr-2 w-4 text-center text-ink2">{i + 1}</span>
                  <span className="mr-auto">{m}</span>
                  <button
                    type="button"
                    className={action}
                    aria-label={"前移 " + m}
                    disabled={!i}
                    onClick={() => shift(i, -1)}
                  >
                    <ArrowUp size={14} />
                  </button>
                  <button
                    type="button"
                    className={action}
                    aria-label={"后移 " + m}
                    disabled={i === chosen.length - 1}
                    onClick={() => shift(i, 1)}
                  >
                    <ArrowDown size={14} />
                  </button>
                </li>
              ))}
            </ol>
          </div>
          <div className="flex items-center justify-between">
            <button
              type="button"
              className="text-ink2 hover:text-ink1"
              onClick={() => setChosen(baseMetrics)}
            >
              恢复默认
            </button>
            <button
              type="button"
              className="rounded-subtle bg-optic px-4 py-2 font-semibold text-[var(--control-ink)]"
              onClick={() => {
                apply({ usChainMetrics: chosen });
                setOpen(false);
              }}
            >
              应用 {chosen.length} 列
            </button>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
