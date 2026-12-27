"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import { Activity, AlertTriangle, Bot, Database, RefreshCw, ShieldCheck, UserPlus, Users } from "lucide-react";
import {
  fmtDateTime,
  fmtSafeInt, syncSource, syncStatus,
  labelOf,
  PLAN_LABELS,
} from "@/components/admin/adminHelpers";
import type { AdminOverviewTyped } from "@/components/admin/adminTypes";
import { OverviewActivityChart } from "@/components/admin/OverviewActivityChart";
import { adminApi } from "@/lib/adminApi";
import { safeNum } from "@/lib/formatters";
import { useTerminalStore } from "@/stores/useTerminalStore";

const VALID_OVERVIEW_DAYS = new Set([7, 14, 30]);

function parseOverviewDays(raw: string | null | undefined): number {
  const n = Number(raw);
  return Number.isInteger(n) && VALID_OVERVIEW_DAYS.has(n) ? n : 14;
}

export function OverviewPanel() {
  const pushToast = useTerminalStore((s) => s.pushToast);
  const searchParams = useSearchParams();
  const urlDays = searchParams?.get("days");
  const [days, setDays] = useState<number>(() => parseOverviewDays(urlDays));
  const [data, setData] = useState<AdminOverviewTyped | null>(null);
  const [loading, setLoading] = useState(true);
  const mountedRef = useRef(true);
  const seqRef = useRef(0);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      seqRef.current += 1;
    };
  }, []);

  useEffect(() => {
    if (urlDays != null) setDays(parseOverviewDays(urlDays));
  }, [urlDays]);

  const loadOverview = useCallback(async () => {
    const seq = ++seqRef.current;
    setLoading(true);
    try {
      const res = await adminApi.getOverview(days);
      if (!mountedRef.current || seq !== seqRef.current) return;
      setData(res);
    } catch (err) {
      if (!mountedRef.current || seq !== seqRef.current) return;
      pushToast({
        title: "加载运营总览失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    } finally {
      if (mountedRef.current && seq === seqRef.current) setLoading(false);
    }
  }, [days, pushToast]);

  useEffect(() => {
    void loadOverview();
    return () => {
      seqRef.current += 1;
    };
  }, [loadOverview]);

  const health = data?.system_health;
  const recentJobs = health?.recent_jobs ?? [];
  const planDist = data?.plan_distribution ?? {};

  const kpiCards = [
    {
      label: "实时在线",
      value: fmtSafeInt(data?.online_count),
      hint: "近 5 分钟心跳或在线会话",
      icon: Activity,
      tone: "text-down",
    },
    {
      label: "总注册用户",
      value: fmtSafeInt(data?.total_users),
      hint: `今日新增 ${fmtSafeInt(data?.new_today)} 人`,
      icon: Users,
      tone: "text-optic",
    },
    {
      label: "今日日活 / 7日 / 30日",
      value: `${fmtSafeInt(data?.dau)} / ${fmtSafeInt(data?.wau)} / ${fmtSafeInt(data?.mau)}`,
      hint: "跨设备去重活跃用户",
      icon: UserPlus,
      tone: "text-gold",
    },
    {
      label: "沉睡用户（14日 / 30日）",
      value: `${fmtSafeInt(data?.dormant_14d)} / ${fmtSafeInt(data?.dormant_30d)}`,
      hint: "正常状态且未活跃天数",
      icon: AlertTriangle,
      tone: "text-purpleWarn",
    },
    {
      label: "今日智能副驾驶调用",
      value: fmtSafeInt(data?.today_ai_calls),
      hint: `限流拦截 ${fmtSafeInt(data?.today_ai_429)} 次`,
      icon: Bot,
      tone: safeNum(data?.today_ai_429, 0) > 0 ? "text-up" : "text-optic",
    },
  ];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <div className="flex items-center gap-1 rounded-lg border border-hairline bg-panel p-1 text-xs">
            {[7, 14, 30].map((d) => (
              <button
                key={d}
                type="button"
                onClick={() => setDays(d)}
                className={`font-mono-num rounded-md px-2.5 py-1 font-medium transition-colors ${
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
            onClick={() => void loadOverview()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-hairline bg-panel px-3 py-1.5 text-xs font-medium text-ink1 hover:border-optic disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            刷新
          </button>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-5">
        {kpiCards.map((card) => {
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

      <OverviewActivityChart
        dailyActivity={data?.daily_activity ?? []}
        planDistribution={planDist}
      />

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
        <section className="panel-card p-4 xl:col-span-5">
          <div className="mb-3 flex items-center gap-2">
            <ShieldCheck className="h-4 w-4 text-optic" />
            <h2 className="text-sm font-bold text-ink1">运行态健康摘要</h2>
          </div>
          <div className="space-y-2 text-xs">
            <div className="subtle-card flex items-center justify-between px-3 py-2">
              <span className="text-ink2">行情数据源状态</span>
              <span className="font-semibold text-ink1">
                {health?.meoz?.meoz_key_configured ? "实盘通道已配置" : "未配置采集"}
                {health?.meoz?.circuit_open_401 ? "（鉴权熔断中）" : ""}
              </span>
            </div>
            <div className="subtle-card flex items-center justify-between px-3 py-2">
              <span className="text-ink2">在线缓存引擎</span>
              <span className="font-semibold text-ink1">
                {health?.redis_enabled ? "分布式缓存已连接" : "进程内缓存降级"}
              </span>
            </div>
            <div className="subtle-card flex items-center justify-between px-3 py-2">
              <span className="text-ink2">事务存储模式</span>
              <span className="font-semibold text-ink1">
                {health?.oltp_backend === "postgresql" ? "主事务数据库" : "本地分析库"}
              </span>
            </div>
            <div className="subtle-card flex items-center justify-between px-3 py-2">
              <span className="text-ink2">套餐分布人数</span>
              <div className="font-mono-num flex items-center gap-2 text-[11px]">
                {Object.entries(planDist).map(([code, cnt]) => (
                  <span key={code} className="rounded bg-panel px-1.5 py-0.5 text-ink1">
                    {labelOf(PLAN_LABELS, code, code)} {fmtSafeInt(cnt)}
                  </span>
                ))}
              </div>
            </div>
          </div>
        </section>

        <section className="panel-card p-4 xl:col-span-7">
          <div className="mb-3 flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Database className="h-4 w-4 text-gold" />
              <h2 className="text-sm font-bold text-ink1">近期行情同步任务</h2>
            </div>
            <span className="font-mono-num text-[11px] text-ink2">
              最近 {recentJobs.length} 条记录
            </span>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-xs">
              <thead>
                <tr className="border-b border-hairline text-left text-[11px] text-ink2">
                  <th className="py-2 pr-3">任务编号</th>
                  <th className="py-2 pr-3">来源模式</th>
                  <th className="py-2 pr-3">目标交易日</th>
                  <th className="py-2 pr-3">状态</th>
                  <th className="py-2">开始时间</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-hairline/60">
                {recentJobs.length === 0 ? (
                  <tr>
                    <td colSpan={5} className="py-6 text-center text-ink2">
                      暂无同步任务记录
                    </td>
                  </tr>
                ) : (
                  recentJobs.map((job) => (
                    <tr key={job.job_id}>
                      <td className="font-mono-num py-2 pr-3 text-[11px] text-ink1">
                        {job.job_id.slice(0, 12)}
                      </td>
                      <td className="py-2 pr-3 text-ink2">{syncSource(job.source_mode)}</td>
                      <td className="font-mono-num py-2 pr-3 text-ink1">
                        {job.target_trade_date || "--"}
                      </td>
                      <td className="py-2 pr-3">
                        <span
                          className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                            job.status?.toUpperCase() === "SUCCESS"
                              ? "bg-down/15 text-down"
                              : job.status?.toUpperCase() === "FAILED"
                              ? "bg-up/15 text-up"
                              : "bg-gold/15 text-gold"
                          }`}
                        >
                          {syncStatus(job.status)}
                        </span>
                      </td>
                      <td className="font-mono-num py-2 text-[11px] text-ink2">
                        {fmtDateTime(job.started_at)}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </section>
      </div>
    </div>
  );
}
