"use client";

import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import type { ApiAccountMembershipResponse } from "@pgc-ai/api-contract";
import { AlertTriangle, CheckCircle2, Crown, Gift, Loader2, Sparkles } from "lucide-react";
import { accountApi } from "@/lib/accountApi";
import { api } from "@/lib/api";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";

export const PLAN_LABELS: Record<string, string> = {
  free: "免费版",
  pro: "专业版",
  vip: "旗舰版",
};

const TIER_CARDS: Array<{
  code: "free" | "pro" | "vip";
  name: string;
  tagline: string;
  bullets: string[];
}> = [
  {
    code: "free",
    name: "免费版",
    tagline: "日常看盘与基础自选研究",
    bullets: [
      "每小时 15 次 / 每日 60 次 AI 诊股与复盘",
      "最多 5 条实时盯盘预警规则",
      "最多 30 只个人自选股分组",
      "每月 20 次选股研选池入池 · 30 次剪报解析",
    ],
  },
  {
    code: "pro",
    name: "专业版",
    tagline: "高频盯盘与深度美股期权看盘",
    bullets: [
      "每小时 60 次 / 每日 300 次 AI 诊股与复盘",
      "最多 30 条实时盯盘预警规则",
      "最多 200 只个人自选股分组",
      "每月 100 次选股研选池 · 200 次剪报解析",
    ],
  },
  {
    code: "vip",
    name: "旗舰版",
    tagline: "全天候多市场实战与高配额度",
    bullets: [
      "每小时 200 次 / 每日 1,200 次 AI 诊股与复盘",
      "最多 100 条实时盯盘预警规则",
      "最多 500 只个人自选股分组",
      "每月 500 次选股研选池 · 1,000 次剪报解析",
    ],
  },
];

const ACTION_LABELS: Record<string, string> = {
  GRANT: "后台开通",
  REDEEM: "卡密兑换",
  EXTEND: "续期延长",
  UPGRADE: "套餐升级",
  DOWNGRADE: "到期回落",
  REVOKE: "权益收回",
};

function fmtDateStr(raw: string | null | undefined): string {
  if (!raw) return "--";
  const d = new Date(raw);
  if (Number.isNaN(d.getTime())) return String(raw).slice(0, 16);
  return d.toLocaleString("zh-CN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

export function MembershipTab({
  membership,
  isLoading,
}: {
  membership: ApiAccountMembershipResponse | undefined;
  isLoading: boolean;
}) {
  const queryClient = useQueryClient();
  const accessToken = useAuthStore((s) => s.accessToken);
  const authUser = useAuthStore((s) => s.authUser);
  const setAuth = useAuthStore((s) => s.setAuth);
  const pushToast = useTerminalStore((s) => s.pushToast);

  const [code, setCode] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [feedback, setFeedback] = useState<{ type: "ok" | "err"; text: string } | null>(null);

  const activeCode = (membership?.plan_code || authUser?.plan_code || "free").toLowerCase();
  const planName = membership?.plan_name || PLAN_LABELS[activeCode] || "免费版";
  const ledger = membership?.recent_ledger ?? membership?.ledger ?? [];

  const handleRedeem = async (e: React.FormEvent) => {
    e.preventDefault();
    const clean = code.trim();
    if (!clean) {
      setFeedback({ type: "err", text: "请输入会员兑换码或卡密" });
      return;
    }
    if (!accessToken) return;
    setSubmitting(true);
    setFeedback(null);
    try {
      const res = await accountApi.redeemCode(accessToken, clean);
      setCode("");
      setFeedback({
        type: "ok",
        text: `兑换成功：已为您开通「${res.plan_name}」（+${res.delta_days} 天）`,
      });
      pushToast({
        title: "会员兑换成功",
        description: `当前方案已更新为 ${res.plan_name}`,
        tone: "success",
      });
      await queryClient.invalidateQueries({ queryKey: ["account", "membership"] });
      const meRes = await api.me(accessToken).catch(() => null);
      if (meRes?.user) {
        setAuth(meRes.user, accessToken);
      }
    } catch (err) {
      const msg = err instanceof Error ? err.message : "兑换失败，请检查兑换码是否正确";
      setFeedback({ type: "err", text: msg });
    } finally {
      setSubmitting(false);
    }
  };

  if (isLoading && !membership) {
    return (
      <div className="panel-card flex items-center justify-center gap-2 py-16 text-xs text-ink2">
        <Loader2 className="h-4 w-4 animate-spin text-optic" />
        正在加载会员与权益信息...
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {/* Current Plan Summary */}
      <section className="panel-card p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="space-y-1">
            <div className="flex items-center gap-2">
              <Crown
                className={`h-4 w-4 ${
                  activeCode === "vip"
                    ? "text-up"
                    : activeCode === "pro"
                    ? "text-gold"
                    : "text-optic"
                }`}
              />
              <span className="text-sm font-bold text-ink1">当前套餐：{planName}</span>
              <span
                className={`rounded px-2 py-0.5 text-[11px] font-semibold ${
                  membership?.status === "active"
                    ? "bg-down/15 text-down"
                    : "bg-subtle text-ink2"
                }`}
              >
                {membership?.is_admin_bypass ? "管理员全权限" : membership?.status === "active" ? "生效中" : "基础状态"}
              </span>
            </div>
            <div className="font-mono-num text-xs text-ink2">
              到期时间：
              <span className="text-ink1">
                {activeCode === "free" && !membership?.expires_at
                  ? "永久基础版"
                  : fmtDateStr(membership?.expires_at)}
              </span>
              {membership?.source && (
                <span className="ml-3 text-ink2">开通来源：{membership.source}</span>
              )}
            </div>
          </div>

          {membership?.is_expiring_soon && (
            <div className="flex items-center gap-1.5 rounded-lg border border-gold/50 bg-gold/10 px-3 py-1.5 text-xs text-gold">
              <AlertTriangle className="h-4 w-4 shrink-0" />
              <span>会员即将到期，建议提前使用兑换码续期</span>
            </div>
          )}
        </div>
      </section>

      {/* Redemption Code Card */}
      <section className="panel-card p-4">
        <div className="mb-2.5 flex items-center gap-2">
          <Gift className="h-4 w-4 text-gold" />
          <h3 className="text-sm font-bold text-ink1">兑换码 / 卡密激活</h3>
        </div>
        <p className="mb-3 text-xs text-ink2">
          输入管理员发放的会员激活卡密即可即时升级或延续有效期。同档位续期自动顺延天数，高档位立即升级生效。
        </p>

        <form onSubmit={handleRedeem} className="flex flex-col gap-2 sm:flex-row">
          <input
            value={code}
            onChange={(e) => {
              setCode(e.target.value);
              if (feedback) setFeedback(null);
            }}
            placeholder="请输入会员兑换码或卡密"
            className="font-mono-num h-9 flex-1 rounded-lg border border-hairline bg-subtle px-3 text-xs text-ink1 outline-none transition-colors placeholder:text-ink2/60 focus:border-optic"
          />
          <button
            type="submit"
            disabled={submitting}
            className="inline-flex h-9 items-center justify-center gap-1.5 rounded-lg bg-optic px-5 text-xs font-bold text-slate-950 transition-opacity hover:opacity-90 disabled:opacity-50"
          >
            {submitting && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
            兑换
          </button>
        </form>

        {feedback && (
          <div
            role="status"
            className={`mt-2.5 flex items-center gap-1.5 rounded-md border px-3 py-2 text-xs ${
              feedback.type === "ok"
                ? "border-down/40 bg-down/10 text-down"
                : "border-up/40 bg-up/10 text-up"
            }`}
          >
            {feedback.type === "ok" ? (
              <CheckCircle2 className="h-3.5 w-3.5 shrink-0" />
            ) : (
              <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
            )}
            <span>{feedback.text}</span>
          </div>
        )}
      </section>

      {/* 3-Tier Plan Matrix */}
      <section className="grid grid-cols-1 gap-3 md:grid-cols-3">
        {TIER_CARDS.map((card) => {
          const isCurrent = activeCode === card.code;
          return (
            <div
              key={card.code}
              className={`panel-card flex flex-col justify-between p-4 ${
                isCurrent ? "border-optic/70 ring-1 ring-optic/30" : ""
              }`}
            >
              <div>
                <div className="flex items-center justify-between">
                  <span className="text-sm font-bold text-ink1">{card.name}</span>
                  {isCurrent && (
                    <span className="inline-flex items-center gap-1 rounded bg-optic/15 px-2 py-0.5 text-[10px] font-bold text-optic">
                      <Sparkles className="h-3 w-3" />
                      当前方案
                    </span>
                  )}
                </div>
                <p className="mt-1 text-[11px] text-ink2">{card.tagline}</p>
                <ul className="mt-3 space-y-1.5 text-xs text-ink1">
                  {card.bullets.map((b) => (
                    <li key={b} className="flex items-start gap-1.5">
                      <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-optic" />
                      <span className="leading-snug">{b}</span>
                    </li>
                  ))}
                </ul>
              </div>
            </div>
          );
        })}
      </section>

      {/* Membership Ledger */}
      <section className="panel-card p-4">
        <h3 className="mb-3 text-sm font-bold text-ink1">权益变动记录</h3>
        <div className="overflow-x-auto rounded border border-hairline">
          <table className="w-full min-w-[600px] text-left text-xs">
            <thead className="border-b border-hairline bg-subtle text-[11px] text-ink2">
              <tr>
                <th className="px-3 py-2 font-medium">记录时间</th>
                <th className="px-3 py-2 font-medium">变动类型</th>
                <th className="px-3 py-2 font-medium">套餐变更</th>
                <th className="px-3 py-2 text-right font-medium">天数变动</th>
                <th className="px-3 py-2 font-medium">变动后到期</th>
                <th className="px-3 py-2 font-medium">说明</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-hairline">
              {ledger.length === 0 ? (
                <tr>
                  <td colSpan={6} className="py-6 text-center text-ink2">
                    暂无会员权益变动记录
                  </td>
                </tr>
              ) : (
                ledger.map((item) => (
                  <tr key={item.ledger_id} className="hover:bg-subtle/50">
                    <td className="font-mono-num whitespace-nowrap px-3 py-2 text-ink2">
                      {fmtDateStr(item.created_at)}
                    </td>
                    <td className="whitespace-nowrap px-3 py-2 font-medium text-ink1">
                      {ACTION_LABELS[item.action] || item.action}
                    </td>
                    <td className="whitespace-nowrap px-3 py-2 text-ink1">
                      {item.from_plan ? `${PLAN_LABELS[item.from_plan] || item.from_plan} → ` : ""}
                      <span className="font-semibold text-optic">
                        {PLAN_LABELS[item.to_plan] || item.to_plan}
                      </span>
                    </td>
                    <td className="font-mono-num whitespace-nowrap px-3 py-2 text-right font-semibold text-ink1">
                      {(item.delta_days ?? 0) > 0 ? `+${item.delta_days ?? 0} 天` : `${item.delta_days ?? 0} 天`}
                    </td>
                    <td className="font-mono-num whitespace-nowrap px-3 py-2 text-ink2">
                      {fmtDateStr(item.expires_after)}
                    </td>
                    <td className="px-3 py-2 text-ink2">{item.note || "--"}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
