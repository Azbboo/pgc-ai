"use client";

import { BellPlus, Copy, X } from "lucide-react";
import type { ApiUsOptionContractItem } from "@pgc-ai/api-contract";
import { contractInputs } from "@/lib/usContractInputs";
import { fmtIvPct, fmtUsd } from "@/lib/usOptionsHelpers";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { easternStamp } from "./usSession";

interface Props {
  contract: ApiUsOptionContractItem;
  onLab: () => void;
  onClose: () => void;
  onRule: () => void;
}
export function ChainSelection({ contract: c, onClose, onLab, onRule }: Props) {
  const toast = useTerminalStore((s) => s.pushToast);
  const priced = contractInputs(c);
  async function copy() {
    try {
      await navigator.clipboard.writeText(c.occ_symbol);
      toast({ title: "合约代码已复制", tone: "info" });
    } catch {
      toast({ title: "请直接选中合约代码复制", tone: "info" });
    }
  }
  return (
    <div className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-1 rounded-subtle bg-optic/[0.07] px-2 py-1.5 text-xs">
      <div className="min-w-[min(180px,100%)] flex-1">
        <div className="flex items-center gap-1">
          <strong className="font-mono-num select-text break-all">{c.occ_symbol}</strong>
          <button
            aria-label="复制合约代码"
            className="grid size-7 shrink-0 place-items-center rounded-subtle text-ink2 hover:bg-subtle hover:text-optic"
            title="复制合约代码"
            onClick={() => void copy()}
          >
            <Copy size={13} />
          </button>
        </div>
        <div className="flex flex-wrap gap-x-2 text-[11px] text-ink2">
          {priced ? (
            <>
              <span>
                按{c.mid && c.mid > 0 ? "中间价" : c.ask && c.ask > 0 ? "卖一价" : "最近成交价"}{" "}
                <b className="font-mono-num text-ink1">{fmtUsd(priced.entry_price)}</b>
              </span>
              <span>
                隐含波动率 <b className="font-mono-num text-ink1">{fmtIvPct(priced.iv)}</b>
              </span>
            </>
          ) : (
            <span className="text-gold">缺权利金或隐含波动率</span>
          )}
          {c.bid != null && c.ask != null && c.bid > c.ask && <span className="text-gold">买卖倒挂</span>}
          {c.traded_at && easternStamp(c.traded_at) && (
            <span className="font-mono-num">成交 {easternStamp(c.traded_at)}</span>
          )}
        </div>
      </div>
      <div className="ml-auto flex items-center gap-1">
        <button
          className="inline-flex h-8 items-center gap-1 rounded-subtle px-2 hover:bg-subtle"
          onClick={onRule}
        >
          <BellPlus size={13} />
          盯盘
        </button>
        <button className="h-8 rounded-subtle bg-optic px-2.5 font-semibold text-[var(--control-ink)]" onClick={onLab}>
          {priced ? "载入沙盘" : "自填假设"}
        </button>
        <button
          className="grid size-7 place-items-center rounded-full text-ink2 hover:bg-subtle"
          title="取消选择"
          aria-label="取消选择合约"
          onClick={onClose}
        >
          <X size={15} />
        </button>
      </div>
    </div>
  );
}
