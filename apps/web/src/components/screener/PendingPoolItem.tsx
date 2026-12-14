"use client";

import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Check, LineChart } from "lucide-react";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { publishMemberChange, refreshMemberViews } from "@/hooks/useMemberChanges";
import { DismissPick } from "@/components/agent/DismissPick";
import { fmtPrice } from "@/lib/formatters";
import { tradingAgentApi } from "@/lib/tradingAgentApi";
import type { ResearchPoolItem } from "@/types/terminal";

export function PendingPoolItem({ item, inspect }: { item: ResearchPoolItem; inspect: () => void }) {
  const client = useQueryClient();
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const token = useAuthStore((s) => s.accessToken);
  const toast = useTerminalStore((s) => s.pushToast);
  const [saving, setSaving] = useState(false);
  const [failure, setFailure] = useState("");
  const summary = item.ai_summary;

  async function decide(action: "CONFIRM_PENDING" | "DISMISS") {
    if (!owner || !token || !item.agent_pick_id || saving) return;
    setSaving(true);
    setFailure("");
    try {
      await tradingAgentApi.pickAction(item.agent_pick_id, { action }, token);
      if (owner !== useAuthStore.getState().authUser?.user_id) return;
      publishMemberChange(owner, "advisor");
      await refreshMemberViews(client, owner, "advisor");
      if (owner !== useAuthStore.getState().authUser?.user_id) return;
      toast({
        title: action === "DISMISS" ? "已忽略当日候选" : item.name + " 已转为个人观察，仓位为零",
        tone: "success",
      });
    } catch (e) {
      if (owner === useAuthStore.getState().authUser?.user_id) {
        setFailure(e instanceof Error ? e.message : "未能保存，请稍后重试");
        void refreshMemberViews(client, owner, "book");
      }
    } finally {
      setSaving(false);
    }
  }
  return (
    <article className="space-y-2.5 rounded-[var(--desk-round)] border border-hairline bg-panel p-3 text-xs leading-5 text-ink1">
      <header className="flex flex-wrap items-center gap-1.5">
        <span className="rounded-lg bg-gold/10 px-2 py-1 text-gold">待核对</span>
        <button
          type="button"
          className="desk-button !text-sm !font-semibold !text-ink1"
          data-preview-symbol={item.symbol}
          data-stock-name={item.name}
          onClick={inspect}
        >
          {item.name}
          <LineChart size={14} />
        </button>
        <time className="font-mono-num tabular-nums ml-auto text-ink2">{item.added_trade_date || summary.trade_date}</time>
      </header>
      <p>{summary.why_watch || "公开盘后研判候选，入选依据尚待补充。"}</p>
      {summary.risk_counterpoints?.map((point, i) => (
        <p key={i} className="text-gold">
          {point}
        </p>
      ))}
      <dl className="grid grid-cols-[auto_1fr_auto] gap-2 rounded-[5px] bg-subtle/70 px-2.5 py-2 text-center text-ink2">
        <div>
          <dt>防守</dt>
          <dd className="font-mono-num tabular-nums text-ink1">{fmtPrice(item.stop_price)}</dd>
        </div>
        <div>
          <dt>观察区间</dt>
          <dd className="font-mono-num tabular-nums text-ink1">
            {fmtPrice(item.strike_low)} – {fmtPrice(item.strike_high)}
          </dd>
        </div>
        <div>
          <dt>目标</dt>
          <dd className="font-mono-num tabular-nums text-ink1">{fmtPrice(item.target_price)}</dd>
        </div>
      </dl>
      <p className="text-ink2">保留后进入个人观察。比例为零，未启用提醒。</p>
      <div className="flex flex-wrap items-center gap-1">
        <button
          type="button"
          disabled={saving || !item.agent_pick_id}
          className="desk-button !rounded-[5px] bg-optic/15 !px-3 !text-optic"
          onClick={() => void decide("CONFIRM_PENDING")}
        >
          <Check size={15} />
          保留观察
        </button>
        <DismissPick busy={saving || !item.agent_pick_id} dismiss={() => void decide("DISMISS")} />
      </div>
      {failure && (
        <p className="text-gold" role="alert">
          {failure}
        </p>
      )}
    </article>
  );
}
