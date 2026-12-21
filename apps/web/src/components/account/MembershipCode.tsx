"use client";

import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import type { ApiCodePreview } from "@pgc-ai/api-contract";
import { Gift, Loader2 } from "lucide-react";
import { accountApi } from "@/lib/accountApi";
import { api } from "@/lib/api";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { fmtDateStr } from "./membershipTime";

const ACTIONS = {
  REDEEM: ["开通", "确认后立即生效。"],
  EXTEND: ["续期", "从现有到期日顺延，后续安排一起后移。"],
  UPGRADE: ["升级", "立即升级。保留原套餐剩余时长，到期后自动恢复。"],
  QUEUE: ["接续", "排在已有权益之后，当前套餐和原定接续日期保持不变。"],
} as const;

function Timeline({ offer }: { offer: ApiCodePreview }) {
  return (
    <div className="mt-3 rounded-subtle bg-subtle p-3 text-xs text-ink2" role="status">
      <div className="flex flex-wrap items-center gap-2">
        <strong className="text-sm text-ink1">
          {offer.plan_name} · {offer.days} 天
        </strong>
        <span>{ACTIONS[offer.action][1]}</span>
      </div>
      <ol className="mt-2 space-y-1">
        {offer.terms.map((term, index) => (
          <li
            key={index}
            className={`flex flex-wrap items-center gap-x-3 gap-y-1 rounded-subtle px-2 py-1.5 ${term.added ? "bg-optic/10 text-optic" : ""}`}
          >
            <span className="min-w-28 font-semibold">
              {index + 1} · {term.plan_name}
              {term.added && " +" + offer.days + " 天"}
            </span>
            <span className="font-mono-num">
              {fmtDateStr(term.starts_at)} 至 {term.expires_at ? fmtDateStr(term.expires_at) : "长期有效"}
            </span>
          </li>
        ))}
      </ol>
      <p className="mt-2 text-[11px]">日期按本地时间预估，以确认时为准。取消预览不消耗兑换码。</p>
    </div>
  );
}

export function MembershipCode() {
  const cache = useQueryClient();
  const token = useAuthStore((s) => s.accessToken);
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const notify = useTerminalStore((s) => s.pushToast);
  const [code, setCode] = useState("");
  const [offer, setOffer] = useState<ApiCodePreview>();
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");

  function reset(value: string) {
    setCode(value);
    setOffer(undefined);
    setError("");
    setSuccess("");
  }

  async function preview(event: React.FormEvent) {
    event.preventDefault();
    if (!token || !owner || !code.trim() || submitting || offer) return;
    setSubmitting(true);
    setError("");
    try {
      const result = await accountApi.previewCode(token, code.trim());
      if (owner === useAuthStore.getState().authUser?.user_id) setOffer(result);
    } catch (err) {
      setError(err instanceof Error ? err.message : "预览失败，请核对兑换码");
    } finally {
      setSubmitting(false);
    }
  }

  async function confirmOffer() {
    if (!offer || !token || !owner || submitting) return;
    setSubmitting(true);
    try {
      const result = await accountApi.redeemCode(token, code.trim(), offer);
      if (owner !== useAuthStore.getState().authUser?.user_id) return;
      reset("");
      const message =
        result.plan_name +
        " " +
        result.delta_days +
        " 天" +
        (offer.action === "QUEUE" ? "已加入接续安排" : "已" + ACTIONS[offer.action][0]);
      setSuccess(message);
      notify({ title: "兑换成功", description: message, tone: "success" });
      void cache.invalidateQueries({ queryKey: ["account", "membership", owner] });
      void cache.invalidateQueries({ queryKey: ["rule-retention", owner] });
      void cache.invalidateQueries({ queryKey: ["account", "research-usage", owner] });
      const me = await api.me(token).catch(() => null);
      const auth = useAuthStore.getState();
      if (me?.user?.user_id === owner && auth.authUser?.user_id === owner && auth.accessToken === token)
        auth.setAuth(me.user, token);
    } catch (err) {
      setOffer(undefined);
      setError(err instanceof Error ? err.message : "未能确认兑换结果，请先核对变动记录");
    } finally {
      setSubmitting(false);
    }
  }

  const primary =
    "inline-flex h-9 items-center justify-center gap-1.5 rounded-subtle bg-optic px-5 text-xs font-bold text-[var(--control-ink)] hover:opacity-90 disabled:opacity-50";
  return (
    <section className="panel-card p-4 text-xs">
      <div className="mb-2.5 flex flex-wrap items-center gap-2">
        <Gift className="h-4 w-4 text-gold" />
        <h3 className="text-sm font-bold text-ink1">兑换会员</h3>
        <span className="text-ink2">同档顺延，升级保留剩余时长，低档可到期接续。</span>
      </div>
      <form onSubmit={preview} className="flex flex-wrap items-center gap-2">
        <input
          value={code}
          disabled={submitting}
          maxLength={64}
          onChange={(e) => reset(e.target.value)}
          aria-label="会员兑换码"
          autoComplete="off"
          spellCheck={false}
          placeholder="请输入会员兑换码"
          className="font-mono-num h-9 min-w-0 grow rounded-subtle border border-hairline bg-subtle px-3 text-xs text-ink1 placeholder:text-ink2 focus:border-optic"
        />
        {!offer && (
          <button type="submit" disabled={submitting || !code.trim()} className={primary}>
            {submitting && <Loader2 className="h-3.5 w-3.5 animate-spin" />}预览兑换
          </button>
        )}
      </form>
      {offer && (
        <>
          <Timeline offer={offer} />
          <div className="mt-3 flex justify-end gap-3">
            <button
              type="button"
              disabled={submitting}
              onClick={() => reset("")}
              className="rounded-subtle px-3 text-ink2 hover:text-ink1"
            >
              取消预览
            </button>
            <button type="button" disabled={submitting} onClick={confirmOffer} className={primary}>
              {submitting ? "正在兑换…" : "确认" + ACTIONS[offer.action][0]}
            </button>
          </div>
        </>
      )}
      {error && (
        <p role="alert" className="mt-2 text-gold">
          {error}
        </p>
      )}
      {success && (
        <p role="status" className="mt-2 text-optic">
          {success}
        </p>
      )}
    </section>
  );
}
