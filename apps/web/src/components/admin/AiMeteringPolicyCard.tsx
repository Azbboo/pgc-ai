"use client";

import { useEffect, useRef, useState } from "react";
import { Save, ShieldCheck, Sliders } from "lucide-react";
import type { ApiAiMeteringPolicyResponse } from "@pgc-ai/api-contract";
import { adminApi } from "@/lib/adminApi";
import { useTerminalStore } from "@/stores/useTerminalStore";

const WEIGHT_LABELS: Array<{ key: string; label: string }> = [
  { key: "analyst", label: "个股诊股" },
  { key: "sentinel", label: "盯盘哨兵" },
  { key: "reviewer", label: "盘后复盘" },
  { key: "kol_review", label: "选手点评" },
  { key: "clip_parser", label: "剪报识图解析" },
  { key: "atlas_factory", label: "产业链图谱" },
  { key: "trading_advisor", label: "作战室参谋" },
  { key: "intel_mission", label: "深度专项调研" },
  { key: "research_quick", label: "快速研究任务" },
  { key: "research_standard", label: "标准研究任务" },
  { key: "research_deep", label: "深度研究任务" },
];

export function AiMeteringPolicyCard({
  policy,
  onSaved,
}: {
  policy: ApiAiMeteringPolicyResponse | null;
  onSaved: (next: ApiAiMeteringPolicyResponse) => void;
}) {
  const pushToast = useTerminalStore((s) => s.pushToast);

  const [dailyBudget, setDailyBudget] = useState("50");
  const [softWarnPct, setSoftWarnPct] = useState("80");
  const [weights, setWeights] = useState<Record<string, number>>({});
  const [saving, setSaving] = useState(false);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  useEffect(() => {
    if (!policy) return;
    setDailyBudget(String(policy.daily_budget_cny ?? 50));
    setSoftWarnPct(String(Math.round((policy.soft_warn_ratio ?? 0.8) * 100)));
    setWeights({ ...(policy.credit_weights ?? {}) });
  }, [policy]);

  const handleSave = async () => {
    const budgetNum = Number(dailyBudget);
    const warnNum = Number(softWarnPct);
    if (!Number.isFinite(budgetNum) || budgetNum < 0) {
      pushToast({ title: "每日预算必须为非负数（0 表示不设上限）", tone: "danger" });
      return;
    }
    if (!Number.isFinite(warnNum) || warnNum < 10 || warnNum > 99) {
      pushToast({ title: "免费版降级预警线需在 10% ~ 99% 之间", tone: "danger" });
      return;
    }
    setSaving(true);
    try {
      const next = await adminApi.updateAiMeteringPolicy({
        daily_budget_cny: Number(budgetNum.toFixed(2)),
        soft_warn_ratio: Number((warnNum / 100).toFixed(2)),
        credit_weights: weights,
      });
      if (!mountedRef.current) return;
      onSaved(next);
      pushToast({ title: "算力点数权重与日预算熔断策略已生效", tone: "success" });
    } catch (err) {
      if (!mountedRef.current) return;
      pushToast({
        title: "保存算力策略失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    } finally {
      if (mountedRef.current) setSaving(false);
    }
  };

  if (!policy) return null;

  return (
    <section className="panel-card space-y-4 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline pb-3">
        <div>
          <div className="flex items-center gap-2 text-sm font-bold text-ink1">
            <Sliders className="h-4 w-4 text-optic" />
            算力点数权重与全站日预算熔断策略
          </div>
          <p className="mt-0.5 text-[11px] text-ink2">
            未成功调用外部大模型或触发预算熔断降级内置规则时，不扣除用户算力点
          </p>
        </div>
        <button
          type="button"
          disabled={saving}
          onClick={() => void handleSave()}
          className="inline-flex items-center gap-1.5 rounded-[5px] bg-optic px-3 py-1.5 text-xs font-semibold text-[var(--control-ink)] hover:opacity-90 disabled:opacity-50"
        >
          <Save className="h-3.5 w-3.5" />
          {saving ? "保存中..." : "保存热更新"}
        </button>
      </div>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <label className="subtle-card block p-3 text-xs transition-[border-color,box-shadow] focus-within:border-optic focus-within:ring-2 focus-within:ring-optic/15">
          <span className="font-semibold text-ink1">全站每日成本熔断红线（人民币 ¥）</span>
          <span className="mt-0.5 block text-[11px] text-ink2">设为 0 表示不设每日熔断上限；达 100% 自动切内置规则</span>
          <input
            type="number"
            min={0}
            step={5}
            value={dailyBudget}
            onChange={(e) => setDailyBudget(e.target.value)}
            className="font-mono-num mt-2 w-full bg-transparent py-1.5 text-xs text-ink1 outline-none"
          />
        </label>

        <label className="subtle-card block p-3 text-xs transition-[border-color,box-shadow] focus-within:border-optic focus-within:ring-2 focus-within:ring-optic/15">
          <span className="font-semibold text-ink1">免费版/访客降级预警线（%）</span>
          <span className="mt-0.5 block text-[11px] text-ink2">达到该比例后优先将免费版与访客切换为内置规则，保留付费用户通道</span>
          <input
            type="number"
            min={10}
            max={99}
            step={5}
            value={softWarnPct}
            onChange={(e) => setSoftWarnPct(e.target.value)}
            className="font-mono-num mt-2 w-full bg-transparent py-1.5 text-xs text-ink1 outline-none"
          />
        </label>
      </div>

      <div>
        <div className="mb-2 flex items-center gap-1.5 text-xs font-semibold text-ink1">
          <ShieldCheck className="h-3.5 w-3.5 text-gold" />
          各功能场景扣点权重（算力点 / 次）
        </div>
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-5">
          {WEIGHT_LABELS.map((item) => (
            <label
              key={item.key}
              className="flex items-center justify-between gap-2 rounded border border-hairline bg-rail px-2.5 py-1.5 text-[11px] transition-[border-color,box-shadow] focus-within:border-optic focus-within:ring-2 focus-within:ring-optic/15"
            >
              <span className="truncate text-ink2">{item.label}</span>
              <input
                type="number"
                min={0}
                max={50}
                value={weights[item.key] ?? 1}
                onChange={(e) => {
                  const val = Math.max(0, Math.min(50, Math.floor(Number(e.target.value) || 0)));
                  setWeights((prev) => ({ ...prev, [item.key]: val }));
                }}
                className="font-mono-num w-12 min-w-0 bg-transparent py-0.5 text-right font-bold text-ink1 outline-none"
              />
            </label>
          ))}
        </div>
      </div>
    </section>
  );
}
