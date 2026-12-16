"use client";

import { useQueryClient } from "@tanstack/react-query";
import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { useEffect, useState } from "react";
import { CommandLog, states } from "./CommandLog";
import type { AdminTriggerSyncResponse } from "./adminTypes";
import { Bot, Database, RefreshCw, Save, Shield } from "lucide-react";
import {
  fmtDateTime,
  fmtSafeInt,
  syncSource,
  syncStatus,
  REGISTRATION_MODE_LABELS,
} from "@/components/admin/adminHelpers";
import type { AdminOpsOverviewTyped } from "@/components/admin/adminTypes";
import { adminApi } from "@/lib/adminApi";
import { useTerminalStore } from "@/stores/useTerminalStore";

interface OpsConfigAndSyncCardProps {
  section: "access" | "model" | "sync";
  overview: AdminOpsOverviewTyped | null;
  loading: boolean;
  onRefresh: () => Promise<void>;
}

const TABLE_LABELS: Record<string, string> = {
  market_pulse_daily: "情绪周期日表",
  daily_quotes: "全市场日线行情",
  intraday_vwap_bars: "分时走势数据",
  sector_anomalies: "板块异动记录",
  theme_rotation_daily: "题材轮动日表",
  stock_selection_pool: "高阶选股池",
  echelon_ladder_daily: "连板梯队记录",
  intel_hot_ranks: "市场热度排行",
  intel_lhb_summary: "龙虎榜席位汇总",
  intel_catalyst_news: "催化资讯",
  intel_clips: "情报剪报",
  users: "注册用户",
};

export function OpsConfigAndSyncCard({ section, overview, loading, onRefresh }: OpsConfigAndSyncCardProps) {
  const queryClient = useQueryClient();
  const [usMarketEnabled, setUsMarketEnabled] = useState(false);
  const isModel = section === "model";
  const pushToast = useTerminalStore((s) => s.pushToast);

  const [registrationMode, setRegistrationMode] = useState<"open" | "invite_only" | "closed">("invite_only");
  const [allowGuest, setAllowGuest] = useState(false);
  const [auditRetentionDays, setAuditRetentionDays] = useState("180");
  const [llmBaseUrl, setLlmBaseUrl] = useState("");
  const [llmModel, setLlmModel] = useState("");
  const [llmSecretInput, setLlmSecretInput] = useState("");
  const [savingSettings, setSavingSettings] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const [syncBusy, setSyncBusy] = useState<string | null>(null);

  useEffect(() => {
    const s = overview?.settings;
    if (!s) return;
    const mode = s.registration_mode;
    setRegistrationMode(mode === "invite_only" || mode === "closed" ? mode : "open");
    setAllowGuest(s.allow_guest_workspace === true);
    setUsMarketEnabled(s.us_market_enabled === true);
    setAuditRetentionDays(String(s.audit_retention_days ?? 180));
    setLlmBaseUrl(s.llm_config?.base_url ?? "");
    setLlmModel(s.llm_config?.model ?? "");
    setLlmSecretInput("");
  }, [overview?.settings]);

  const handleSaveSettings = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!overview || loading || savingSettings || section === "sync") return;
    const daysNum = Number(auditRetentionDays);
    if (!isModel && (!Number.isInteger(daysNum) || daysNum < 30 || daysNum > 3650)) {
      pushToast({ title: "审计日志保留天数需在 30~3650 之间", tone: "warn" });
      return;
    }

    const trimmedSecret = llmSecretInput.trim();
    const llmPayload: { base_url?: string; model?: string; api_key?: string } = {
      base_url: llmBaseUrl.trim(),
      model: llmModel.trim(),
    };
    // Omit api_key completely when input is blank so stored server secret is preserved
    if (trimmedSecret.length > 0) {
      llmPayload.api_key = trimmedSecret;
    }

    setSavingSettings(true);
    try {
      await adminApi.updateSettings(
        isModel
          ? { llm_config: llmPayload }
          : {
              registration_mode: registrationMode,
              allow_guest_workspace: allowGuest,
              us_market_enabled: usMarketEnabled,
              audit_retention_days: daysNum,
            }
      );
      if (!isModel) await queryClient.invalidateQueries({ queryKey: ["public-config"] });
      setLlmSecretInput("");
      pushToast({ title: isModel ? "模型服务已保存" : "访问设置已保存", tone: "success" });
      await onRefresh();
    } catch (err) {
      pushToast({
        title: "保存平台设置失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    } finally {
      setSavingSettings(false);
    }
  };

  const runSyncTask = async (key: string, label: string, fn: () => Promise<AdminTriggerSyncResponse>) => {
    setSyncBusy(key);
    try {
      const res = await fn();
      const state = res.outcome;
      setRefresh((n) => n + 1);
      pushToast({
        title: label + " · " + (state ? states[state] : "待核对"),
        description: res.outcome_note ?? "请在任务记录中查看结果",
        tone:
          state === "done" ? "success" : state === "failed" ? "danger" : state === "queued" ? "info" : "warn",
      });
      if (state !== "queued") await onRefresh();
    } catch (err) {
      pushToast({
        title: `${label}失败`,
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    } finally {
      setSyncBusy(null);
    }
  };

  const llmConfigured = Boolean(overview?.settings?.llm_config?.llm_configured);
  const recentJobs = overview?.recent_jobs ?? [];
  const tableCounts = overview?.table_counts ?? {};

  return (
    <>
      {section !== "sync" ? (
        <form onSubmit={(e) => void handleSaveSettings(e)} className="panel-card space-y-4 p-4 text-xs">
          <div className="flex items-center justify-between border-b border-hairline pb-2.5">
            <div className="flex items-center gap-2">
              <Shield className="h-4 w-4 text-optic" />
              <h2 className="text-sm font-bold text-ink1">{isModel ? "研究模型" : "成员注册与访客权限"}</h2>
            </div>
            <span className="font-mono-num text-[11px] text-ink2">
              更新于 {fmtDateTime(overview?.settings?.updated_at, true)}
            </span>
          </div>

          <fieldset disabled={!overview || savingSettings || loading} className="space-y-4">
            {!isModel ? (
              <>
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <label className="space-y-1">
                    <span className="text-[11px] text-ink2">注册准入模式</span>
                    <PrecisionSelect
                      variant="field"
                      value={registrationMode}
                      onChange={(mode) => setRegistrationMode(mode === "invite_only" || mode === "closed" ? mode : "open")}
                      options={Object.entries(REGISTRATION_MODE_LABELS)}
                    />
                  </label>
                  <label className="space-y-1">
                    <span className="text-[11px] text-ink2">操作日志留存天数（30~3650）</span>
                    <input
                      type="number"
                      min={30}
                      max={3650}
                      value={auditRetentionDays}
                      onChange={(e) => setAuditRetentionDays(e.target.value)}
                      className="font-mono-num w-full rounded-md border border-hairline bg-subtle px-2.5 py-1.5 text-ink1"
                    />
                  </label>
                </div>

                <label className="flex cursor-pointer items-start gap-2 rounded-lg border border-hairline bg-subtle p-3">
                  <input
                    type="checkbox"
                    checked={allowGuest}
                    onChange={(e) => setAllowGuest(e.target.checked)}
                    className="mt-0.5 accent-optic"
                  />
                  <span>
                    <span className="font-medium text-ink1">允许未登录访客浏览公开行情</span>
                    <span className="mt-1 block text-xs leading-relaxed text-ink2">
                      {allowGuest
                        ? "访客可浏览行情、榜单和公开复盘。用户个人记录和写入操作仍需登录。"
                        : "私人模式下，未登录访客只能查看产品介绍、登录和注册页。"}
                    </span>
                  </span>
                </label>
                <label className="flex cursor-pointer items-start gap-2 rounded-lg border border-hairline bg-subtle p-3">
                  <input
                    type="checkbox"
                    checked={usMarketEnabled}
                    onChange={(e) => setUsMarketEnabled(e.target.checked)}
                    className="mt-0.5 accent-optic"
                  />
                  <span>
                    <span className="font-medium text-ink1">开放美股与期权工作台（普通成员可见）</span>
                    <span className="mt-1 block text-xs leading-relaxed text-ink2">
                      关闭时普通内测成员隐藏美股入口，管理员仍可进入调试
                    </span>
                  </span>
                </label>
              </>
            ) : (
              <div className="subtle-card space-y-2.5 p-3">
                <div className="flex items-center justify-between">
                  <span className="flex items-center gap-1.5 font-semibold text-ink1">
                    <Bot className="h-3.5 w-3.5 text-gold" />
                    全局智能模型配置
                  </span>
                  <span
                    className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                      llmConfigured ? "bg-down/15 text-down" : "bg-gold/15 text-gold"
                    }`}
                  >
                    {llmConfigured ? "已配置" : "尚未配置"}
                  </span>
                </div>

                <label className="block space-y-1">
                  <span className="text-[11px] text-ink2">模型服务地址</span>
                  <input
                    value={llmBaseUrl}
                    onChange={(e) => setLlmBaseUrl(e.target.value)}
                    placeholder="例如：https://llm.example.com/v1"
                    className="font-mono-num w-full rounded-md border border-hairline bg-panel px-2.5 py-1.5 text-ink1"
                  />
                </label>
                <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                  <label className="space-y-1">
                    <span className="text-[11px] text-ink2">模型名称</span>
                    <input
                      value={llmModel}
                      onChange={(e) => setLlmModel(e.target.value)}
                      placeholder="例如：deepseek-chat"
                      className="font-mono-num w-full rounded-md border border-hairline bg-panel px-2.5 py-1.5 text-ink1"
                    />
                  </label>
                  <label className="space-y-1">
                    <span className="text-[11px] text-ink2">访问密钥（服务端加密保存）</span>
                    <input
                      type="password"
                      autoComplete="new-password"
                      value={llmSecretInput}
                      onChange={(e) => setLlmSecretInput(e.target.value)}
                      placeholder={llmConfigured ? "已配置（留空保持不变）" : "输入服务密钥"}
                      className="font-mono-num w-full rounded-md border border-hairline bg-panel px-2.5 py-1.5 text-ink1"
                    />
                  </label>
                </div>
              </div>
            )}
          </fieldset>

          <div className="flex justify-end">
            <button
              type="submit"
              disabled={savingSettings || !overview || loading}
              className="inline-flex items-center gap-1.5 rounded-md bg-optic px-4 py-1.5 font-semibold text-[var(--control-ink)] hover:opacity-90 disabled:opacity-50"
            >
              <Save className="h-3.5 w-3.5" />
              {savingSettings ? "保存中..." : isModel ? "保存模型服务" : "保存访问设置"}
            </button>
          </div>
        </form>
      ) : (
        <section className="panel-card space-y-3 p-4 text-xs">
          <div className="flex items-center justify-between border-b border-hairline pb-2.5">
            <div className="flex items-center gap-2">
              <Database className="h-4 w-4 text-gold" />
              <h2 className="text-sm font-bold text-ink1">行情同步</h2>
            </div>
            <span className="text-[11px] text-ink2">
              {!overview
                ? "读取中"
                : overview.meoz?.meoz_key_configured
                  ? "已配置行情采集"
                  : "未配置行情采集"}
            </span>
          </div>

          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            <button
              type="button"
              disabled={syncBusy !== null || loading}
              onClick={() => void runSyncTask("dir", "同步全市场股票目录", () => adminApi.syncDirectory())}
              className="inline-flex items-center justify-center gap-1 rounded-md border border-hairline bg-subtle px-2.5 py-2 font-medium text-ink1 hover:border-optic disabled:opacity-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${syncBusy === "dir" ? "animate-spin" : ""}`} />
              同步股票目录
            </button>
            <button
              type="button"
              disabled={syncBusy !== null || loading}
              onClick={() => void runSyncTask("sync", "刷新近 20 日行情", () => adminApi.triggerMarketSync())}
              className="inline-flex items-center justify-center gap-1 rounded-md border border-hairline bg-subtle px-2.5 py-2 font-medium text-ink1 hover:border-optic disabled:opacity-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${syncBusy === "sync" ? "animate-spin" : ""}`} />
              刷新20日行情
            </button>
            <button
              type="button"
              disabled={syncBusy !== null || loading}
              onClick={() => void runSyncTask("screener", "刷新选股行情", () => adminApi.refreshScreener())}
              className="inline-flex items-center justify-center gap-1 rounded-md border border-hairline bg-subtle px-2.5 py-2 font-medium text-ink1 hover:border-optic disabled:opacity-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${syncBusy === "screener" ? "animate-spin" : ""}`} />
              刷新选股池
            </button>
            <button
              type="button"
              disabled={syncBusy !== null || loading}
              onClick={() =>
                void runSyncTask("intel", "刷新全网情报", () => adminApi.refreshIntel({ mode: "all" }))
              }
              className="inline-flex items-center justify-center gap-1 rounded-md border border-hairline bg-subtle px-2.5 py-2 font-medium text-ink1 hover:border-optic disabled:opacity-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${syncBusy === "intel" ? "animate-spin" : ""}`} />
              刷新情报库
            </button>
          </div>

          <CommandLog refresh={refresh} onSettled={() => void onRefresh()} />
          <div className="grid grid-cols-3 gap-2 sm:grid-cols-4">
            {Object.entries(tableCounts)
              .slice(0, 8)
              .map(([tbl, count]) => (
                <div key={tbl} className="subtle-card px-2.5 py-1.5">
                  <div className="truncate text-[10px] text-ink2">{TABLE_LABELS[tbl] || "其他数据"}</div>
                  <div className="font-mono-num text-xs font-bold text-ink1">{fmtSafeInt(count)}</div>
                </div>
              ))}
          </div>

          <div className="max-h-36 overflow-auto rounded-lg border border-hairline">
            <table className="w-full border-collapse text-[11px]">
              <thead className="sticky top-0 border-b border-hairline bg-rail text-left text-ink2">
                <tr>
                  <th className="px-2.5 py-1.5">行情同步历史</th>
                  <th className="px-2.5 py-1.5">来源</th>
                  <th className="px-2.5 py-1.5">状态</th>
                  <th className="px-2.5 py-1.5">开始时间</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-hairline/60">
                {recentJobs.length === 0 ? (
                  <tr>
                    <td colSpan={4} className="py-4 text-center text-ink2">
                      暂无同步记录
                    </td>
                  </tr>
                ) : (
                  recentJobs.map((j) => (
                    <tr key={j.job_id}>
                      <td className="font-mono-num px-2.5 py-1.5 text-ink1">{j.job_id.slice(0, 10)}</td>
                      <td className="px-2.5 py-1.5 text-ink2">{syncSource(j.source_mode)}</td>
                      <td className="px-2.5 py-1.5 text-ink1">{syncStatus(j.status)}</td>
                      <td className="font-mono-num px-2.5 py-1.5 text-ink2">
                        {fmtDateTime(j.started_at, true)}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </>
  );
}
