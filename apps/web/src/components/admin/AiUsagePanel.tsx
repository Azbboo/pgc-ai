"use client";

import { useCallback, useEffect, useState } from "react";
import { AlertTriangle, Bot, Clock, Cpu, RefreshCw } from "lucide-react";
import type { ApiAdminAiUsageResponse } from "@pgc-ai/api-contract";
import {
  fmtDateTime,
  fmtLatencyMs,
  fmtSafeInt,
  fmtSafeRate,
  labelOf,
  PLAN_LABELS,
} from "@/components/admin/adminHelpers";
import { AiUsageCharts } from "@/components/admin/AiUsageCharts";
import { adminApi } from "@/lib/adminApi";
import { safeNum } from "@/lib/formatters";
import { useTerminalStore } from "@/stores/useTerminalStore";

export function AiUsagePanel() {
  const pushToast = useTerminalStore((s) => s.pushToast);

  const [days, setDays] = useState(14);
  const [agentRole, setAgentRole] = useState("");
  const [data, setData] = useState<ApiAdminAiUsageResponse | null>(null);
  const [loading, setLoading] = useState(true);

  const loadUsage = useCallback(async () => {
    setLoading(true);
    try {
      const res = await adminApi.getAiUsage({
        days,
        agent_role: agentRole || undefined,
        top_limit: 15,
      });
      setData(res);
    } catch (err) {
      pushToast({
        title: "加载智能用量监控失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    } finally {
      setLoading(false);
    }
  }, [agentRole, days, pushToast]);

  useEffect(() => {
    void loadUsage();
  }, [loadUsage]);

  const totalCalls = safeNum(data?.total_calls, 0);
  const okCalls = safeNum(data?.ok_calls, 0);
  const rateLimited = safeNum(data?.rate_limited_calls, 0);
  const llmCalls = safeNum(data?.llm_calls, 0);
  const fallbackCalls = safeNum(data?.fallback_calls, 0);

  const kpis = [
    {
      label: "总调用次数",
      value: fmtSafeInt(totalCalls),
      hint: `成功率 ${fmtSafeRate(okCalls, totalCalls)}`,
      icon: Bot,
      tone: "text-optic",
    },
    {
      label: "限流拦截 / 异常",
      value: `${fmtSafeInt(rateLimited)} / ${fmtSafeInt(data?.error_calls)}`,
      hint: `限流率 ${fmtSafeRate(rateLimited, totalCalls)}`,
      icon: AlertTriangle,
      tone: rateLimited > 0 ? "text-gold" : "text-down",
    },
    {
      label: "外部大模型 / 内置规则",
      value: `${fmtSafeInt(llmCalls)} / ${fmtSafeInt(fallbackCalls)}`,
      hint: `外部模型占比 ${fmtSafeRate(llmCalls, llmCalls + fallbackCalls)}`,
      icon: Cpu,
      tone: "text-purpleWarn",
    },
    {
      label: "平均响应耗时",
      value: fmtLatencyMs(data?.avg_latency_ms),
      hint: `统计周期近 ${days} 日`,
      icon: Clock,
      tone: "text-ink1",
    },
  ];

  const topUsers = data?.top_users ?? [];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-bold text-ink1">智能用量与成本监控</h1>
          <p className="text-xs text-ink2">追踪副驾驶调用量、外部大模型消耗占比、限流告警与高频用户排行</p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label="按助手角色筛选"
            value={agentRole}
            onChange={(e) => setAgentRole(e.target.value)}
            className="rounded-lg border border-hairline bg-panel px-2.5 py-1.5 text-xs text-ink1"
          >
            <option value="">全部助手角色</option>
            <option value="diagnose">个股诊断</option>
            <option value="sentinel">异动哨兵</option>
            <option value="daily_review">每日复盘</option>
            <option value="us_copilot">美股期权助手</option>
          </select>

          <div className="flex items-center gap-1 rounded-lg border border-hairline bg-panel p-1 text-xs">
            {[7, 14, 30].map((d) => (
              <button
                key={d}
                type="button"
                onClick={() => setDays(d)}
                className={`font-mono-num rounded-md px-2.5 py-1 font-medium ${
                  days === d ? "bg-optic text-slate-950 font-bold" : "text-ink2 hover:text-ink1"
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
                <th className="px-4 py-2 text-right">成功次数</th>
                <th className="px-4 py-2 text-right">触发限流</th>
                <th className="px-4 py-2 text-right">平均耗时</th>
                <th className="px-4 py-2">最近调用</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-hairline/60">
              {topUsers.length === 0 ? (
                <tr>
                  <td colSpan={7} className="py-8 text-center text-ink2">暂无用户消耗排行数据</td>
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
                    <td className="font-mono-num px-4 py-2 text-right text-down">
                      {fmtSafeInt(u.ok_calls)}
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
