"use client";

import { useState } from "react";
import { Check, SlidersHorizontal, X } from "lucide-react";
import type { AgentProposalItem } from "@/types/tradingAgent";
import { formatProposalTypeLabel, shortCode } from "./warRoomFormat";

interface WarRoomProposalCardProps {
  proposal: AgentProposalItem;
  onResolve: (
    proposalId: string,
    decision: "ACCEPT" | "MODIFY_ACCEPT" | "REJECT",
    payloadOverride?: Record<string, unknown>
  ) => void;
}

function numStr(val: unknown): string {
  const n = Number(val);
  return Number.isFinite(n) && n > 0 ? String(n) : "";
}

export function WarRoomProposalCard({ proposal, onResolve }: WarRoomProposalCardProps) {
  const payload = proposal.payload ?? {};
  const ptype = String(proposal.proposal_type || "").toUpperCase();
  const isPlanLike = ptype === "BATTLE_PLAN_UPSERT" || ptype === "RISK_BOOK_PLAN";
  const isMonitor = ptype === "MONITOR_RULE_CREATE";
  const isEvo = ptype === "STRATEGY_EVOLUTION";
  const canEdit = isPlanLike || isMonitor;

  const [editing, setEditing] = useState(false);
  const [plannedPct, setPlannedPct] = useState(() => numStr(payload.planned_pct) || "15");
  const [strikeLow, setStrikeLow] = useState(() => numStr(payload.strike_low));
  const [strikeHigh, setStrikeHigh] = useState(() => numStr(payload.strike_high));
  const [stopPrice, setStopPrice] = useState(() => numStr(payload.stop_price));
  const [threshold, setThreshold] = useState(() => numStr(payload.threshold));
  const [ruleNote, setRuleNote] = useState(() => String(payload.note ?? ""));

  const handleModifyAccept = () => {
    const override: Record<string, unknown> = {};
    if (isPlanLike) {
      const pct = Number(plannedPct);
      if (Number.isFinite(pct) && pct > 0) override.planned_pct = Math.round(pct);
      const sl = Number(strikeLow);
      if (Number.isFinite(sl) && sl > 0) override.strike_low = sl;
      const sh = Number(strikeHigh);
      if (Number.isFinite(sh) && sh > 0) override.strike_high = sh;
      const sp = Number(stopPrice);
      if (Number.isFinite(sp) && sp > 0) override.stop_price = sp;
    } else if (isMonitor) {
      const th = Number(threshold);
      if (Number.isFinite(th) && th > 0) override.threshold = th;
      if (ruleNote.trim()) override.note = ruleNote.trim().slice(0, 120);
    }
    onResolve(proposal.proposal_id, "MODIFY_ACCEPT", override);
  };

  return (
    <div className="space-y-2 rounded-xl border border-gold/45 bg-panel p-3.5">
      <div className="flex items-center justify-between gap-2">
        <div className="flex min-w-0 flex-wrap items-center gap-1.5">
          <span className="rounded bg-optic/15 px-1.5 py-0.5 text-[10px] font-semibold text-optic">
            {formatProposalTypeLabel(ptype)}
          </span>
          <span className="truncate text-xs font-bold text-ink1">{proposal.title}</span>
        </div>
        {proposal.symbol && (
          <span className="font-mono-num shrink-0 rounded bg-gold/15 px-1.5 py-0.5 text-[10.5px] font-semibold text-gold">
            {shortCode(proposal.symbol)}
          </span>
        )}
      </div>

      <p className="text-[11.5px] leading-relaxed text-ink2">{proposal.rationale}</p>

      {isEvo && (
        <div className="rounded-lg border border-optic/30 bg-optic/5 px-2.5 py-1.5 text-[10.5px] text-ink2">
          审批通过后仅写入影子进化提案，不会直接改动线上生效策略。
        </div>
      )}

      {editing && canEdit && (
        <div className="space-y-2 rounded-lg border border-hairline bg-subtle/60 p-2.5 text-[11px]">
          {isPlanLike && (
            <div className="grid grid-cols-2 gap-2">
              <label className="space-y-1">
                <span className="text-[10px] text-ink2">计划仓位 (%)</span>
                <input
                  type="number"
                  min={5}
                  max={40}
                  step={5}
                  value={plannedPct}
                  onChange={(e) => setPlannedPct(e.target.value)}
                  className="font-mono-num w-full rounded border border-hairline bg-panel px-2 py-1 text-xs text-ink1"
                />
              </label>
              <label className="space-y-1">
                <span className="text-[10px] text-ink2">止损防守价</span>
                <input
                  type="number"
                  step="0.01"
                  value={stopPrice}
                  onChange={(e) => setStopPrice(e.target.value)}
                  className="font-mono-num w-full rounded border border-hairline bg-panel px-2 py-1 text-xs text-ink1"
                />
              </label>
              <label className="space-y-1">
                <span className="text-[10px] text-ink2">低吸下沿</span>
                <input
                  type="number"
                  step="0.01"
                  value={strikeLow}
                  onChange={(e) => setStrikeLow(e.target.value)}
                  className="font-mono-num w-full rounded border border-hairline bg-panel px-2 py-1 text-xs text-ink1"
                />
              </label>
              {ptype === "BATTLE_PLAN_UPSERT" && (
                <label className="space-y-1">
                  <span className="text-[10px] text-ink2">低吸上沿</span>
                  <input
                    type="number"
                    step="0.01"
                    value={strikeHigh}
                    onChange={(e) => setStrikeHigh(e.target.value)}
                    className="font-mono-num w-full rounded border border-hairline bg-panel px-2 py-1 text-xs text-ink1"
                  />
                </label>
              )}
            </div>
          )}

          {isMonitor && (
            <div className="grid grid-cols-2 gap-2">
              <label className="space-y-1">
                <span className="text-[10px] text-ink2">预警阈值</span>
                <input
                  type="number"
                  step="0.01"
                  value={threshold}
                  onChange={(e) => setThreshold(e.target.value)}
                  className="font-mono-num w-full rounded border border-hairline bg-panel px-2 py-1 text-xs text-ink1"
                />
              </label>
              <label className="space-y-1">
                <span className="text-[10px] text-ink2">提醒备注</span>
                <input
                  type="text"
                  value={ruleNote}
                  onChange={(e) => setRuleNote(e.target.value)}
                  placeholder="可填写触发纪律说明"
                  className="w-full rounded border border-hairline bg-panel px-2 py-1 text-xs text-ink1"
                />
              </label>
            </div>
          )}

          <div className="flex items-center justify-end gap-1.5 pt-1">
            <button
              type="button"
              onClick={() => setEditing(false)}
              className="rounded border border-hairline bg-panel px-2.5 py-1 text-[11px] text-ink2 hover:text-ink1"
            >
              取消
            </button>
            <button
              type="button"
              onClick={handleModifyAccept}
              className="rounded bg-gold px-2.5 py-1 text-[11px] font-bold text-slate-950 hover:opacity-90"
            >
              修改并采纳
            </button>
          </div>
        </div>
      )}

      <div className="flex items-center gap-2 pt-1">
        <button
          type="button"
          onClick={() => onResolve(proposal.proposal_id, "ACCEPT")}
          className="inline-flex flex-1 items-center justify-center gap-1 rounded-lg bg-optic px-3 py-1.5 text-xs font-bold text-slate-950 hover:opacity-90"
        >
          <Check className="h-3.5 w-3.5" />
          一键采纳写回
        </button>
        {canEdit && (
          <button
            type="button"
            onClick={() => setEditing((v) => !v)}
            className="inline-flex items-center justify-center gap-1 rounded-lg border border-gold/45 bg-gold/10 px-2.5 py-1.5 text-xs font-semibold text-gold hover:bg-gold hover:text-slate-950"
          >
            <SlidersHorizontal className="h-3.5 w-3.5" />
            调参采纳
          </button>
        )}
        <button
          type="button"
          onClick={() => onResolve(proposal.proposal_id, "REJECT")}
          className="inline-flex items-center justify-center gap-1 rounded-lg border border-hairline bg-subtle px-3 py-1.5 text-xs text-ink2 hover:text-ink1"
        >
          <X className="h-3.5 w-3.5" />
          忽略
        </button>
      </div>
    </div>
  );
}
