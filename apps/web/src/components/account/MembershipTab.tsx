"use client";

import type { ApiAccountMembershipResponse } from "@pgc-ai/api-contract";
import { AlertTriangle, Crown, Loader2, Sparkles } from "lucide-react";
import { useAuthStore } from "@/stores/useTerminalStore";
import { MembershipCode } from "./MembershipCode";
import { fmtDateStr } from "./membershipTime";

export const PLAN_LABELS: Record<string, string> = {
  free: "免费版",
  pro: "专业版",
  vip: "旗舰版",
};

const SOURCE_LABELS: Record<string, string> = {
  ADMIN_GRANT: "管理员开通",
  CODE_REDEEM: "兑换码",
  DEFAULT: "注册开通",
  TRIAL: "注册体验",
  RESUMED: "原套餐恢复",
};

const QUOTA_ROWS = [
  ["ai_calls_per_day", "每日研究额度", "点"],
  ["ai_calls_per_hour", "每小时研究额度", "点"],
  ["max_monitor_rules", "每市场盯盘规则", "条"],
  ["max_watchlist", "自选股", "只"],
  ["research_pool_monthly", "每月研选入池", "次"],
  ["clips_monthly", "每月剪报解析", "次"],
] as const;

const ACTION_LABELS: Record<string, string> = {
  QUEUE: "到期接续",
  TRIAL: "注册体验",
  GRANT: "后台开通",
  REDEEM: "会员兑换",
  EXTEND: "续期延长",
  UPGRADE: "套餐升级",
  DOWNGRADE: "到期回落",
  REVOKE: "权益收回",
};

export function MembershipTab({
  membership,
  isLoading,
}: {
  membership: ApiAccountMembershipResponse | undefined;
  isLoading: boolean;
}) {
  const authUser = useAuthStore((s) => s.authUser);

  const activeCode = (membership?.plan_code || authUser?.plan_code || "free").toLowerCase();
  const planName = membership?.plan_name || PLAN_LABELS[activeCode] || "免费版";
  const plans = membership?.available_plans ?? [];
  const planLabels = { ...PLAN_LABELS, ...Object.fromEntries(plans.map((p) => [p.plan_code, p.name])) };
  const active = membership?.status?.toUpperCase() === "ACTIVE";
  const ledger = membership?.recent_ledger ?? membership?.ledger ?? [];

  if (isLoading && !membership) {
    return (
      <div className="panel-card flex items-center justify-center gap-2 py-16 text-xs text-ink2">
        <Loader2 className="h-4 w-4 animate-spin text-optic" />
        正在加载会员与权益信息...
      </div>
    );
  }

  if (!membership) {
    return (
      <div role="status" className="panel-card p-4 text-xs text-ink2">
        未能获取会员权益，请稍后重新打开。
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
                  activeCode === "vip" ? "text-up" : activeCode === "pro" ? "text-gold" : "text-optic"
                }`}
              />
              <span className="text-sm font-bold text-ink1">当前套餐：{planName}</span>
              <span
                className={`rounded-subtle px-2 py-0.5 text-[11px] font-semibold ${
                  active ? "bg-statusSuccess/15 text-ink1" : "bg-subtle text-ink2"
                }`}
              >
                {membership?.is_admin_bypass ? "管理员全权限" : active ? "生效中" : "基础状态"}
              </span>
            </div>
            <div className="font-mono-num text-xs text-ink2">
              到期时间：
              <span className="text-ink1">
                {activeCode === "free" && !membership?.expires_at
                  ? "永久基础版"
                  : membership.expires_at
                    ? fmtDateStr(membership.expires_at)
                    : "长期有效"}
              </span>
              {membership?.source && (
                <span className="ml-3 text-ink2">
                  开通来源：{SOURCE_LABELS[membership.source] ?? "会员服务"}
                </span>
              )}
            </div>
          </div>

          {membership?.is_expiring_soon && !membership.scheduled_plans?.length && (
            <div className="flex items-center gap-1.5 rounded-subtle border border-gold/50 bg-gold/10 px-3 py-1.5 text-xs text-gold">
              <AlertTriangle className="h-4 w-4 shrink-0" />
              <span>会员即将到期，建议提前使用兑换码续期</span>
            </div>
          )}
        </div>
        {!!membership.scheduled_plans?.length && (
          <ol className="mt-3 grid gap-1.5">
            {membership.scheduled_plans.map((plan, i) => (
              <li
                key={plan.starts_at}
                className="flex flex-wrap items-center gap-x-4 gap-y-1 rounded-subtle bg-optic/5 px-3 py-2 text-xs text-ink2"
              >
                <span className="font-semibold text-optic">
                  {i + 1} · 接续{plan.plan_name}
                </span>
                <div className="font-mono-num flex flex-wrap gap-x-1 gap-y-1">
                  <span>{fmtDateStr(plan.starts_at)} 起</span>
                  <span>{plan.expires_at ? "至 " + fmtDateStr(plan.expires_at) : "长期有效"}</span>
                </div>
              </li>
            ))}
          </ol>
        )}
      </section>

      <MembershipCode key={authUser?.user_id} />

      {plans.length > 0 && (
        <section className="panel-card overflow-hidden">
          <header className="flex flex-wrap items-baseline justify-between gap-2 px-4 py-3">
            <h3 className="text-sm font-bold text-ink1">套餐权益对比</h3>
            <span className="text-[11px] text-ink2">我的额度包含个人调整，用量明细见「额度与用量」</span>
          </header>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-y border-hairline bg-subtle">
                <tr>
                  <th scope="col" className="whitespace-nowrap px-4 py-3 font-medium text-ink2">
                    权益
                  </th>
                  <th scope="col" className="whitespace-nowrap px-4 py-3 text-right font-semibold text-optic">
                    我的额度
                  </th>
                  {plans.map((plan) => (
                    <th
                      scope="col"
                      key={plan.plan_code}
                      className="min-w-28 px-4 py-3 text-right font-bold text-ink1"
                    >
                      {plan.name}
                      {plan.plan_code === activeCode && (
                        <span className="ml-2 inline-flex items-center gap-1 text-[11px] text-optic">
                          <Sparkles className="h-3 w-3" />
                          当前
                        </span>
                      )}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-hairline">
                {QUOTA_ROWS.map(([key, label, unit]) => (
                  <tr key={key}>
                    <th scope="row" className="whitespace-nowrap px-4 py-2.5 font-medium text-ink2">
                      {label}
                    </th>
                    <td className="font-mono-num whitespace-nowrap bg-optic/5 px-4 py-2.5 text-right font-bold text-optic">
                      {membership.is_admin_bypass
                        ? "不设限"
                        : Number.isFinite(membership.quotas[key])
                          ? `${membership.quotas[key].toLocaleString("zh-CN")} ${unit}`
                          : "—"}
                    </td>
                    {plans.map((plan) => (
                      <td
                        key={plan.plan_code}
                        className="font-mono-num whitespace-nowrap px-4 py-2.5 text-right text-ink1"
                      >
                        {Number.isFinite(plan.quotas[key])
                          ? `${plan.quotas[key].toLocaleString("zh-CN")} ${unit}`
                          : "—"}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {/* Membership Ledger */}
      <section className="panel-card p-4">
        <h3 className="mb-3 text-sm font-bold text-ink1">权益变动记录</h3>
        <div className="overflow-x-auto rounded-subtle border border-hairline">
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
                      {item.from_plan ? `${planLabels[item.from_plan] || item.from_plan} → ` : ""}
                      <span className="font-semibold text-optic">
                        {planLabels[item.to_plan] || item.to_plan}
                      </span>
                    </td>
                    <td className="font-mono-num whitespace-nowrap px-3 py-2 text-right font-semibold text-ink1">
                      {(item.delta_days ?? 0) > 0
                        ? `+${item.delta_days ?? 0} 天`
                        : `${item.delta_days ?? 0} 天`}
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
