"use client";

import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Check } from "lucide-react";
import { formatPoolPatternLabel, formatPoolText } from "@/lib/poolLabels";
import { PoolCardSummary } from "./PoolCardSummary";
import css from "./PlanPoolCard.module.css";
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
  const [expanded, setExpanded] = useState(false);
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
    <article className={css.card}>
      <PoolCardSummary item={item} inspect={inspect} expanded={expanded} toggle={() => setExpanded(!expanded)}
        summary={formatPoolPatternLabel(item.pattern_label || item.source_tag) || "待核对入选依据"}>
        <button onClick={inspect}>看图</button>
        <button className={css.record} disabled={saving || !item.agent_pick_id} onClick={() => void decide("CONFIRM_PENDING")}>
          <Check size={13} />保留观察
        </button>
      </PoolCardSummary>
      {expanded && (
        <div className={css.drawer}>
          <p className="text-ink2">保留后仓位为零，不启用提醒。
            <time className="font-mono-num">{item.added_trade_date || summary.trade_date}</time>
          </p>
          <p>{formatPoolText(summary.why_watch) || "入选依据待补充。"}</p>
          {summary.risk_counterpoints?.map((point, i) => (
            <p key={i} className="text-gold">{formatPoolText(point)}</p>
          ))}
          <div className="font-mono-num flex flex-wrap gap-2 text-[11px] tabular-nums">
            <span>防守 {fmtPrice(item.stop_price)}</span>
            <span>观察 {fmtPrice(item.strike_low)}~{fmtPrice(item.strike_high)}</span>
            <span>目标 {fmtPrice(item.target_price)}</span>
          </div>
          <DismissPick busy={saving || !item.agent_pick_id} dismiss={() => void decide("DISMISS")} />
        </div>
      )}
      {failure && <p className="text-gold" role="alert">{failure}</p>}
    </article>
  );
}
