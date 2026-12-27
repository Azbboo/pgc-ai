"use client";

import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { useCallback, useEffect, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import { AlertTriangle, Bot, Coins, Cpu, Flame, RefreshCw, ShieldAlert } from "lucide-react";
import type {
  ApiAdminAiUsageResponse,
  ApiAiMeteringPolicyResponse,
} from "@pgc-ai/api-contract";
import {
  fmtDateTime,
  fmtLatencyMs,
  fmtSafeInt,
  fmtSafeRate,
  labelOf,
  PLAN_LABELS,
} from "@/components/admin/adminHelpers";
import { AiMeteringPolicyCard } from "@/components/admin/AiMeteringPolicyCard";
import { AiUsageCharts } from "@/components/admin/AiUsageCharts";
import { adminApi } from "@/lib/adminApi";
import { safeNum } from "@/lib/formatters";
import { useTerminalStore } from "@/stores/useTerminalStore";

function fmtCny(val: unknown): string {
  const n = safeNum(val, 0);
  return `¥${n.toFixed(n >= 10 ? 2 : 4)}`;
}

function fmtTokens(val: unknown): string {
  const n = safeNum(val, 0);
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(2)}M`;
  if (n >= 1_000) return `${(n / 1_000).toFixed(1)}K`;
  return String(Math.round(n));
}

const VALID_USAGE_DAYS = new Set([7, 14, 30]);

function parseUsageDays(raw: string | null | undefined): number {
  const n = Number(raw);
  return Number.isInteger(n) && VALID_USAGE_DAYS.has(n) ? n : 14;
}

export function AiUsagePanel() {
  const pushToast = useTerminalStore((s) => s.pushToast);
  const searchParams = useSearchParams();
  const urlKey = searchParams?.toString() ?? "";
  const urlDays = searchParams?.get("days");
  const urlAgentRole = searchParams?.get("agent_role")?.trim() ?? "";

  const [days, setDays] = useState(() => parseUsageDays(urlDays));
  const [agentRole, setAgentRole] = useState(urlAgentRole);
  const [data, setData] = useState<ApiAdminAiUsageResponse | null>(null);
  const [policy, setPolicy] = useState<ApiAiMeteringPolicyResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const mountedRef = useRef(true);
  const seqRef = useRef(0);
  const prevUrlKeyRef = useRef(urlKey);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      seqRef.current += 1;
    };
  }, []);

  useEffect(() => {
    if (prevUrlKeyRef.current === urlKey) return;
    prevUrlKeyRef.current = urlKey;
    setDays(parseUsageDays(urlDays));
    setAgentRole(urlAgentRole);
  }, [urlAgentRole, urlDays, urlKey]);

  const loadUsage = useCallback(async () => {
    if (!mountedRef.current) return;
    const seq = ++seqRef.current;
    setLoading(true);
    try {
      const [res, pol] = await Promise.all([
        adminApi.getAiUsage({
          days,
          agent_role: agentRole || undefined,
          top_limit: 15,
        }),
        adminApi.getAiMeteringPolicy(),
      ]);
      if (!mountedRef.current || seq !== seqRef.current) return;
      setData(res);
      setPolicy(pol);
    } catch (err) {
      if (!mountedRef.current || seq !== seqRef.current) return;
      pushToast({
        title: "加载智能用量监控失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    } finally {
      if (mountedRef.current && seq === seqRef.current) setLoading(false);
    }
  }, [agentRole, days, pushToast]);

  useEffect(() => {
    void loadUsage();
    return () => {
      seqRef.current += 1;
    };
  }, [loadUsage]);

  const totalCalls = safeNum(data?.total_calls, 0);
  const okCalls = safeNum(data?.ok_calls, 0);
  const rateLimited = safeNum(data?.rate_limited_calls, 0);
  const llmCalls = safeNum(data?.llm_calls, 0);
  const fallbackCalls = safeNum(data?.fallback_calls, 0);
  const totalTokens = safeNum(data?.total_tokens, 0);
  const totalCredits = safeNum(data?.total_credits_charged, 0);
  const totalCostCny = safeNum(data?.total_est_cost_cny, 0);
  const budget = data?.budget_status ?? policy?.budget_status;
  const budgetPct = Math.min(100, Math.round(safeNum(budget?.usage_ratio, 0) * 100));

  const kpis = [
    {
      label: "周期总调用 / 实扣算力点",
      value: `${fmtSafeInt(totalCalls)} / ${fmtSafeInt(totalCredits)} 点`,
      hint: `成功率 ${fmtSafeRate(okCalls, totalCalls)} · 平均 ${fmtLatencyMs(data?.avg_latency_ms)}`,
      icon: Bot,
      tone: "text-optic",
    },
    {
      label: "预估模型总成本 / 字符量",
      value: fmtCny(totalCostCny),
      hint: `累计 ${fmtTokens(totalTokens)} tokens（输入 ${fmtTokens(data?.total_prompt_tokens)}）`,
      icon: Coins,
      tone: "text-gold",
    },
    {
      label: "外部大模型 / 内置规则",
      value: `${fmtSafeInt(llmCalls)} / ${fmtSafeInt(fallbackCalls)}`,
      hint: `外部模型占比 ${fmtSafeRate(llmCalls, llmCalls + fallbackCalls)}`,
      icon: Cpu,
      tone: "text-purpleWarn",
    },
    {
      label: "限流拦截 / 执行异常",
      value: `${fmtSafeInt(rateLimited)} / ${fmtSafeInt(data?.error_calls)}`,
      hint: `限流率 ${fmtSafeRate(rateLimited, totalCalls)}`,
      icon: AlertTriangle,
      tone: rateLimited > 0 ? "text-gold" : "text-down",
    },
  ];

  const topUsers = data?.top_users ?? [];
  const byModel = data?.by_model ?? [];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">

        <div className="flex flex-wrap items-center gap-2">
          <PrecisionSelect
            variant="compact"
            aria-label="按助手角色筛选"
            value={agentRole}
            onChange={setAgentRole}
            options={[
              ["", "全部助手角色"],
              ["analyst", "个股诊股"],
              ["sentinel", "盯盘哨兵"],
              ["reviewer", "盘后复盘"],
              ["trading_advisor", "作战室参谋"],
              ["intel_mission", "深度专项调研"],
              ["research_quick", "快速研究任务"],
              ["research_standard", "标准研究任务"],
              ["research_deep", "深度研究任务"],
              ["clip_parser", "复盘剪报拆解"],
              ["kol_review", "选手点评研判"],
              ["atlas_factory", "产业链图谱"],
            ]}
          />

          <div className="flex items-center gap-1 rounded-lg border border-hairline bg-panel p-1 text-xs">
            {[7, 14, 30].map((d) => (
              <button
                key={d}
                type="button"
                onClick={() => setDays(d)}
                className={`font-mono-num rounded-md px-2.5 py-1 font-medium ${
                  days === d ? "bg-optic text-[var(--control-ink)] font-bold" : "text-ink2 hover:text-ink1"
                }`}
              >
                近 {d} 日
              </button>
            ))}
          </div>

          <button
            type="button"
            disabled={loading}
            onClick={() => void loadUsage()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-hairline bg-panel px-3 py-1.5 text-xs text-ink1 hover:border-optic"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            刷新
          </button>
        </div>
      </div>

      {budget && (
        <section className="panel-card space-y-2 p-3.5">
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
            <div className="flex items-center gap-2 font-bold text-ink1">
              <Flame className="h-4 w-4 text-gold" />
              今日全站算力预算水位（{budget.date || "今日"}）
              <span
                className={`rounded border px-1.5 py-0.5 text-[10px] font-bold ${
                  budget.state === "HARD_STOP"
                    ? "border-up/60 bg-up/15 text-up"
                    : budget.state === "SOFT_WARN"
                    ? "border-gold/60 bg-gold/15 text-gold"
                    : "border-down/50 bg-down/10 text-down"
                }`}
              >
                {budget.state === "HARD_STOP"
                  ? "已触发全站熔断（自动切内置规则）"
                  : budget.state === "SOFT_WARN"
                  ? "预警期（免费版/访客已降级）"
                  : "运行正常"}
              </span>
            </div>
            <div className="font-mono-num text-ink1">
              已消耗 <b>{fmtCny(budget.spent_cny)}</b> /{" "}
              <span className="text-ink2">
                {safeNum(budget.daily_budget_cny, 0) <= 0 ? "不限" : fmtCny(budget.daily_budget_cny)}
              </span>{" "}
              <span className="text-ink2">({fmtTokens(budget.spent_tokens)} tokens)</span>
            </div>
          </div>
          <div className="h-2 w-full overflow-hidden rounded-full bg-rail">
            <div
              className={`h-full rounded-full transition-all ${
                budget.state === "HARD_STOP"
                  ? "bg-up"
                  : budget.state === "SOFT_WARN"
                  ? "bg-gold"
                  : "bg-optic"
              }`}
              style={{ width: `${safeNum(budget.daily_budget_cny, 0) <= 0 ? 8 : budgetPct}%` }}
            />
          </div>
          {budget.state !== "NORMAL" && (
            <div className="flex items-center gap-1.5 text-[11px] text-gold">
              <ShieldAlert className="h-3.5 w-3.5 shrink-0" />
              <span>
                {budget.state === "HARD_STOP"
                  ? "今日已达全站 100% 预算红线，所有外部模型请求已平滑降级至内置规则引擎；在下方调高每日预算保存后可立即恢复。"
                  : "今日已触及预警比例，免费版与访客自动切换为内置规则引擎，专业版与旗舰版用户继续保留外部模型优先通道。"}
              </span>
            </div>
          )}
        </section>
      )}

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {kpis.map((card) => {
          const Icon = card.icon;
          return (
            <div key={card.label} className="panel-card p-3.5">
              <div className="flex items-center justify-between">
                <span className="text-xs text-ink2">{card.label}</span>
                <Icon className={`h-4 w-4 ${card.tone}`} />
              </div>
              <div className="font-mono-num mt-2 text-xl font-bold text-ink1">
                {loading && !data ? "--" : card.value}
              </div>
              <div className="mt-1 text-[11px] text-ink2">{card.hint}</div>
            </div>
          );
        })}
      </div>

      <AiUsageCharts
        dailyTrend={data?.daily_trend ?? []}
        byRole={data?.by_role ?? []}
        byEngine={data?.by_engine ?? []}
      />

      {byModel.length > 0 && (
        <section className="panel-card p-4">
          <div className="mb-2.5 flex items-center justify-between">
            <h2 className="text-sm font-bold text-ink1">外部模型调用与成本分布</h2>
            <span className="text-[11px] text-ink2">按模型单价表实时折算</span>
          </div>
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
            {byModel.map((m) => (
              <div
                key={m.model_name}
                className="subtle-card flex items-center justify-between px-3 py-2 text-xs"
              >
                <div className="min-w-0">
                  <div className="truncate font-semibold text-ink1">{m.model_name}</div>
                  <div className="font-mono-num text-[11px] text-ink2">
                    {fmtSafeInt(m.count)} 次 ({safeNum(m.share_pct, 0).toFixed(1)}%) · {fmtTokens(m.total_tokens)}
                  </div>
                </div>
                <span className="font-mono-num font-bold text-gold">{fmtCny(m.est_cost_cny)}</span>
              </div>
            ))}
          </div>
        </section>
      )}

      <AiMeteringPolicyCard
        policy={policy}
        onSaved={(next) => {
          if (!mountedRef.current) return;
          setPolicy(next);
          void loadUsage();
        }}
      />

      <section className="panel-card overflow-hidden">
        <div className="flex items-center justify-between border-b border-hairline px-4 py-3">
          <h2 className="text-sm font-bold text-ink1">用户消耗排行</h2>
          <span className="font-mono-num text-[11px] text-ink2">前 {topUsers.length} 名</span>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-xs">
            <thead className="border-b border-hairline bg-rail text-left text-[11px] text-ink2">
              <tr>
                <th className="px-4 py-2">用户</th>
                <th className="px-4 py-2">套餐</th>
                <th className="px-4 py-2 text-right">总调用</th>
                <th className="px-4 py-2 text-right">实扣算力点</th>
                <th className="px-4 py-2 text-right">预估成本</th>
                <th className="px-4 py-2 text-right">触发限流</th>
                <th className="px-4 py-2 text-right">平均耗时</th>
                <th className="px-4 py-2">最近调用</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-hairline/60">
              {topUsers.length === 0 ? (
                <tr>
                  <td colSpan={8} className="py-8 text-center text-ink2">暂无用户消耗排行数据</td>
                </tr>
              ) : (
                topUsers.map((u) => (
                  <tr key={u.user_id}>
                    <td className="px-4 py-2">
                      <div className="font-semibold text-ink1">{u.display_name || u.username}</div>
                      <div className="font-mono-num text-[10px] text-ink2">@{u.username}</div>
                    </td>
                    <td className="px-4 py-2 text-ink2">{labelOf(PLAN_LABELS, u.plan_code)}</td>
                    <td className="font-mono-num px-4 py-2 text-right font-semibold text-ink1">
                      {fmtSafeInt(u.total_calls)}
                    </td>
                    <td className="font-mono-num px-4 py-2 text-right font-semibold text-optic">
                      {fmtSafeInt(u.credits_charged)} 点
                    </td>
                    <td className="font-mono-num px-4 py-2 text-right text-gold">
                      {fmtCny(u.est_cost_cny)}
                    </td>
                    <td className="font-mono-num px-4 py-2 text-right text-gold">
                      {fmtSafeInt(u.rate_limited_calls)}
                    </td>
                    <td className="font-mono-num px-4 py-2 text-right text-ink2">
                      {fmtLatencyMs(u.avg_latency_ms)}
                    </td>
                    <td className="font-mono-num px-4 py-2 text-[11px] text-ink2">
                      {fmtDateTime(u.last_call_at)}
                    </td>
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
