"use client";

import * as Dialog from "@/components/shared/ControlledDialog";
import { useState } from "react";
import type { ApiUsOptionContractItem } from "@pgc-ai/api-contract";
import { contractInputs } from "@/lib/usContractInputs";
import { daysToExpiry, usToday } from "./usSession";

interface Props {
  contract: ApiUsOptionContractItem;
  onClose: () => void;
  onApply: (premium: number, iv: number) => void;
}

export function UsManualAssumptions({ contract, onClose, onApply }: Props) {
  const [premium, setPremium] = useState("");
  const [volatility, setVolatility] = useState("");
  const inputs = contractInputs({ mid: Number(premium), iv: Number(volatility) / 100 });
  return (
    <Dialog.Root open onOpenChange={(open) => !open && onClose()}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-40 bg-black/60 backdrop-blur-sm" />
        <Dialog.Content className="fixed left-1/2 top-1/2 z-50 max-h-[86dvh] w-[92vw] max-w-sm -translate-x-1/2 -translate-y-1/2 overflow-auto rounded-card bg-panel p-5 text-xs shadow-2xl">
          <Dialog.Title className="text-sm font-semibold">用假设参数推演</Dialog.Title>
          <Dialog.Description className="mt-2 leading-5 text-ink2">
            <span className="font-mono-num block text-ink1">{contract.occ_symbol}</span>
            缺少有效权利金或隐含波动率。请自行填写，两项只用于本次模拟。
          </Dialog.Description>
          <form className="mt-4 space-y-3" onSubmit={(e) => {
            e.preventDefault();
            if (inputs && (daysToExpiry(contract.expiration, usToday()) ?? -1) >= 0) {
              onApply(inputs.entry_price, inputs.iv);
            }
          }}>
            <label className="block">假设权利金（美元/股）
              <input data-initial-focus required type="number" min="0.01" step="0.01" value={premium}
                onChange={(e) => setPremium(e.target.value)}
                className="font-mono-num mt-1 block h-9 w-full rounded-subtle bg-subtle px-3" />
            </label>
            <label className="block">假设隐含波动率（%）
              <input required type="number" min="1" max="500" step="0.01" value={volatility}
                onChange={(e) => setVolatility(e.target.value)}
                className="font-mono-num mt-1 block h-9 w-full rounded-subtle bg-subtle px-3" />
            </label>
            <div className="flex justify-end gap-2 pt-2">
              <Dialog.Close type="button" className="rounded-subtle px-3 py-2 text-ink2 hover:bg-subtle">取消</Dialog.Close>
              <button type="submit" disabled={!inputs} className="rounded-subtle bg-optic px-3 py-2 font-semibold text-[var(--control-ink)] disabled:opacity-40">带入沙盘</button>
            </div>
          </form>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
