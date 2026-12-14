"use client";

import { ResearchStatement } from "./ResearchStatement";
import { RuleRetention } from "./RuleRetention";
import type { ApiAccountMembershipResponse } from "@pgc-ai/api-contract";
import { Gauge, Info, Loader2, Sparkles } from "lucide-react";

const QUOTA_LABELS: Record<string, string> = {
  ai_calls_per_hour: "每小时 AI 算力点",
  ai_calls_per_day: "每日 AI 算力点",
  max_monitor_rules: "A 股盯盘候选数",
  max_watchlist: "个人自选股收藏数",
  research_pool_monthly: "月度选股研选池入池数",
  clips_monthly: "月度研报剪报解析数",
};

interface QuotaRowSpec {
  key: string;
  label: string;
  unit: string;
  used: number;
  limit: number;
}

function safeInt(val: unknown, fallback = 0): number {
  const n = Number(val);
  return Number.isFinite(n) && n >= 0 ? Math.floor(n) : fallback;
}

export function QuotaUsageTab({
  membership,
  isLoading,
}: {
  membership: ApiAccountMembershipResponse | undefined;
  isLoading: boolean;
}) {
  if (isLoading && !membership) {
    return (
      <div className="panel-card flex items-center justify-center gap-2 py-16 text-xs text-ink2">
        <Loader2 className="h-4 w-4 animate-spin text-optic" />
        正在核算当前套餐额度与实时用量...
      </div>
    );
  }

  if (!membership) {
    return <div role="status" className="panel-card p-4 text-xs text-ink2">未能获取额度用量，请稍后重新打开。</div>;
  }
  const quotas = membership.quotas;
  const usage = membership?.usage ?? {};
  const overrides = membership?.overrides ?? [];
  const isBypass = Boolean(membership?.is_admin_bypass);

  const rows: QuotaRowSpec[] = [
    {
      key: "max_monitor_rules",
      label: "实时盯盘预警规则",
      unit: "条",
      used: safeInt(usage.monitor_rules_used),
      limit: safeInt(quotas.max_monitor_rules),
    },
    {
      key: "max_watchlist",
      label: "个人自选 · 不含初始示例",
      unit: "只",
      used: safeInt(usage.watchlist_used),
      limit: safeInt(quotas.max_watchlist),
    },
    {
      key: "research_pool_monthly",
      label: "本月选股研选池入池",
      unit: "次",
      used: safeInt(usage.research_pool_month_used),
      limit: safeInt(quotas.research_pool_monthly),
    },
    {
      key: "clips_monthly",
      label: "本月研报剪报解析",
      unit: "次",
      used: safeInt(usage.clips_month_used),
      limit: safeInt(quotas.clips_monthly),
    },
  ];

  return (
    <div className="space-y-4">
      {isBypass && (
        <div className="flex items-center gap-2 rounded-lg border border-optic/40 bg-optic/10 px-4 py-2.5 text-xs text-optic">
          <Sparkles className="h-4 w-4 shrink-0" />
          <span>管理员不受套餐额度限制。</span>
        </div>
      )}

      <ResearchStatement />
      <RuleRetention />

      <section className="panel-card p-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Gauge className="h-4 w-4 text-optic" />
            <h3 className="text-sm font-bold text-ink1">个人工具用量</h3>
          </div>
          <span className="text-[11px] text-ink2">
            盯盘名额按市场分别计算。
          </span>
        </div>

        <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
          {rows.map((row) => {
            const denom = Math.max(1, row.limit);
            const pct = isBypass ? 0 : Math.min(100, Math.round((row.used / denom) * 100));
            const over = !isBypass && row.used >= row.limit;
            const near = !isBypass && !over && pct >= 80;
            const barColor = over ? "bg-up" : near ? "bg-gold" : "bg-optic";

            return (
              <div key={row.key} className="subtle-card space-y-2 p-3">
                <div className="flex items-center justify-between gap-2 text-xs">
                  <span className="font-semibold text-ink1">{row.label}</span>
                  <span className="font-mono-num text-ink1">
                    <b>{row.used}</b> /{" "}
                    <span className="text-ink2">{isBypass ? "不限" : `${row.limit} ${row.unit}`}</span>
                  </span>
                </div>
                <div className="h-2 w-full overflow-hidden rounded-full bg-panel">
                  <div
                    className={`h-full rounded-full transition-all ${barColor}`}
                    style={{ width: `${pct}%` }}
                  />
                </div>
                <div className="font-mono-num flex items-center justify-between text-[11px] text-ink2">
                  <span>{isBypass ? "管理员不限额" : `已使用 ${pct}%`}</span>
                  {over && <span className="font-semibold text-up">已达当前上限</span>}
                  {near && <span className="font-semibold text-gold">接近上限</span>}
                </div>
              </div>
            );
          })}
        </div>
      </section>

      {overrides.length > 0 && (
        <section className="panel-card p-4">
          <h3 className="mb-2.5 text-sm font-bold text-ink1">专项额度调整</h3>
          <div className="space-y-2">
            {overrides.map((ov, idx) => {
              const qk = String(ov.quota_key || "");
              const val = ov.override_value ?? ov.value ?? "--";
              const reason = String(ov.reason || "管理员专项调整");
              const exp = ov.expires_at ? String(ov.expires_at).slice(0, 16) : "长期有效";
              return (
                <div
                  key={`${qk}-${idx}`}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-hairline bg-subtle px-3 py-2 text-xs"
                >
                  <div>
                    <span className="font-semibold text-ink1">{QUOTA_LABELS[qk] || qk}</span>
                    <span className="ml-2 text-ink2">({reason})</span>
                  </div>
                  <div className="font-mono-num flex items-center gap-3">
                    <span className="font-bold text-optic">调整为 {String(val)}</span>
                    <span className="text-[11px] text-ink2">有效期：{exp}</span>
                  </div>
                </div>
              );
            })}
          </div>
        </section>
      )}

      <section className="panel-card p-4">
        <div className="flex items-start gap-2.5 text-xs text-ink2">
          <Info className="mt-0.5 h-4 w-4 shrink-0 text-optic" />
          <div className="space-y-1 leading-relaxed">
            <div className="font-semibold text-ink1">额度用完后还能做什么</div>
            <p>研究额度用完时，依赖平台模型的分析会暂停。看盘、记账、价格提醒、个人笔记、已保存的报告与数据导出仍可使用。</p>
            <p>会员到期后自选、账本和提醒记录全部保留。可在上方调整盯盘顺序，预览接续套餐的运行清单。</p>
          </div>
        </div>
      </section>
    </div>
  );
}
