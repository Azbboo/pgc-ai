"use client";

import type { ApiUsFlowEventItem as Event } from "@pgc-ai/api-contract";
import { ArrowUpRight, X } from "lucide-react";
import { fmtRatio } from "@/lib/formatters";
import { fmtIvPct, fmtUsd } from "@/lib/usOptionsHelpers";
import { FLOW_TAG_LABELS, flowEventToLabDraft } from "@/lib/usLabHelpers";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { OptionTermTooltip } from "./OptionTermTooltip";
import { direction } from "./flowGroups";
import { daysToExpiry, easternStamp, expiryText, flowBlockedReason, flowEvidence } from "./usSession";
import { flowStatus } from "./flowStatus";
import { useQuoteClock } from "./useQuoteClock";

interface Props {
  event: Event;
  today: string;
  close: () => void;
}
export function FlowEvidence({ event: e, today, close }: Props) {
  const s = useTerminalStore.getState;
  const now = useQuoteClock();
  const source = flowEvidence(e);
  const block = flowBlockedReason(e, today);
  const snap = source === "快照估算";
  const label =
    source === "来源待核"
      ? "来源待核"
      : snap
        ? e.reference === "mid"
          ? "区间内买卖中间价"
          : e.reference === "last"
            ? "区间内最近成交价"
            : "参考价待核"
        : "成交参考价";
  const open = () => {
    s().setUsCycleFilter("ALL");
    s().setUsSelectedSymbol(e.underlying);
    s().setUsSelectedExpiration((daysToExpiry(e.expiration, today) ?? -1) >= 0 ? e.expiration : null);
    s().setUsChainLayout({ usChainView: "chain", usChainRange: "all", usChainSide: "both" });
    s().setActiveView("us_options");
  };
  return (
    <div className="flex h-full min-h-0 flex-col gap-2 px-4 pt-3 text-xs">
      <div className="flex items-start justify-between">
        <div>
          <div className="flex items-baseline gap-2">
            <span className="font-mono-num text-lg font-bold">
              {e.underlying} {e.strike}
            </span>
            <OptionTermTooltip
              term={e.option_type === "call" ? "Call" : "Put"}
              className={e.option_type === "call" ? "text-up" : "text-down"}
            />
            <span className="text-ink2">{expiryText(e.expiration, today)}</span>
          </div>
          <span className="font-mono-num break-all text-ink2">{e.occ_symbol}</span>
        </div>
        <button
          type="button"
          aria-label="关闭证据"
          onClick={close}
          className="grid size-8 place-items-center rounded-subtle text-ink2 hover:bg-subtle"
        >
          <X size={15} />
        </button>
      </div>
      <div className="flex flex-1 flex-col gap-3 overflow-auto overscroll-contain">
        <div className="rounded-subtle bg-rail p-3">
          <div className="flex items-center justify-between text-ink2">
            <span>
              {source} · {flowStatus([e], now).split(" · ")[0]}
            </span>
            <span>{direction(e)}</span>
          </div>
          <div className="font-mono-num my-2 text-xl font-bold text-gold">{fmtUsd(e.notional_usd)}</div>
          <p className="font-mono-num text-ink2">
            {fmtUsd(e.last_price, 4)} × {e.size} 张 × 100 股
          </p>
          <p className="mt-1 text-[11px] text-ink2">
            {label} · 名义权利金{snap ? "估算" : "，四舍五入前汇总"}
          </p>
        </div>
        <div className="space-y-2" aria-label="异动证据">
          {snap && (
            <div className="flex items-center justify-between text-ink2">
              前次快照 <span className="font-mono-num">{easternStamp(e.interval_start) || "待核"}</span>
            </div>
          )}
          <div className="flex items-center justify-between text-ink2">
            {snap ? "本次快照" : "事件时间"}
            <span className="font-mono-num text-ink1">{easternStamp(e.ts) || "待核"}</span>
          </div>
          {e.reported_at && (
            <div className="flex items-center justify-between text-ink2">
              记录时间 <span className="font-mono-num">{easternStamp(e.reported_at) || "待核"}</span>
            </div>
          )}
          <p className="text-right text-[11px] text-ink2">以上均为美东时间</p>
          {snap && (
            <div className="flex items-center justify-between text-ink2">
              累计成交（张）{" "}
              <span className="font-mono-num text-ink1">
                {e.previous_volume ?? "—"} → {e.volume ?? "—"}（+{e.size}）
              </span>
            </div>
          )}
          <div className="flex items-center justify-between text-ink2">
            买一 / 卖一{" "}
            <span className="font-mono-num text-ink1">
              {fmtUsd(e.bid)} / {fmtUsd(e.ask)}
            </span>
          </div>
          <div className="flex items-center justify-between text-ink2">
            成交量 / 未平仓量{" "}
            <span className="font-mono-num text-ink1">
              {e.volume ?? "—"} / {e.open_interest ?? "—"} · {fmtRatio(e.vol_oi_ratio)}
            </span>
          </div>
          <div className="flex items-center justify-between text-ink2">
            隐含波动率 <b className="font-mono-num text-ink1">{fmtIvPct(e.iv)}</b>
          </div>
        </div>
        <p className="rounded-subtle bg-subtle p-3 leading-5 text-ink2">
          <b className="text-ink1">{FLOW_TAG_LABELS[e.flow_tag] || "类型待核"} </b>
          {e.min_size && e.min_notional && (
            <span>
              筛选下限为 {e.min_size} 张、{fmtUsd(e.min_notional, 0)}。
            </span>
          )}
          {source === "来源待核"
            ? "现有记录缺少可靠的成交或快照依据，不能据此推断方向。"
            : snap
              ? "两次快照之间可能有多笔交易，无法由累计量差确认主动方向、开平仓或实际成交总额。沙盘按买入一张假设推演。"
              : "按成交与当时报价的相对位置估计方向，无法确认交易者意图或开平仓。"}
        </p>
      </div>
      <div className="grid grid-cols-2 gap-2 py-3">
        <button
          type="button"
          onClick={open}
          className="h-9 rounded-subtle bg-subtle font-semibold hover:text-optic"
        >
          查看期权链
        </button>
        <button
          type="button"
          disabled={!!block}
          title={block ?? "进入沙盘"}
          className="flex items-center justify-center gap-1 rounded-subtle bg-optic font-semibold text-[var(--control-ink)] disabled:opacity-40"
          onClick={() => {
            if (!block)
              s().loadUsLabDraft({
                ...flowEventToLabDraft(e),
                strategyName: e.underlying + " · " + source + " · 异动推演",
              });
          }}
        >
          {block ?? "进入沙盘"}
          {!block && <ArrowUpRight size={14} />}
        </button>
      </div>
    </div>
  );
}
