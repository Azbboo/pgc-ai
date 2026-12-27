"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { RefreshCw, Save } from "lucide-react";
import type { ApiAdminPlanItem } from "@pgc-ai/api-contract";
import {
  FEATURE_KEY_LABELS,
  labelOf,
  parseNonNegativeInt,
  PLAN_LABELS,
  QUOTA_KEY_LABELS,
} from "@/components/admin/adminHelpers";
import { adminApi } from "@/lib/adminApi";
import { useTerminalStore } from "@/stores/useTerminalStore";

interface EditablePlanDraft {
  plan_code: string;
  name: string;
  tier_rank: number;
  description: string;
  enabled: boolean;
  quotas: Record<string, string>;
  features: Record<string, boolean>;
}

const QUOTA_ORDER = [
  "ai_calls_per_hour",
  "ai_calls_per_day",
  "max_monitor_rules",
  "max_watchlist",
  "research_pool_monthly",
  "clips_monthly",
];

const FEATURE_ORDER = [
  "ashare_basic",
  "public_review",
  "advanced_screener",
  "priority_compute",
];

function isRetiredUsFeatureKey(key: string): boolean {
  return key.startsWith("us_options_");
}

function toDraft(item: ApiAdminPlanItem): EditablePlanDraft {
  const quotas: Record<string, string> = {};
  for (const k of new Set([...QUOTA_ORDER, ...Object.keys(item.quotas ?? {})])) {
    quotas[k] = String(item.quotas?.[k] ?? 0);
  }
  // Preserve any legacy backend boolean keys (e.g. us_options_*) in state so PUT remains backward-compatible,
  // while hiding retired US options toggles from the A-share commercial UI.
  const features: Record<string, boolean> = {};
  for (const k of new Set([...FEATURE_ORDER, ...Object.keys(item.features ?? {})])) {
    features[k] = Boolean(item.features?.[k]);
  }
  return {
    plan_code: item.plan_code,
    name: item.name,
    tier_rank: item.tier_rank,
    description: item.description || "",
    enabled: item.enabled ?? true,
    quotas,
    features,
  };
}

export function MembershipPlansTab() {
  const pushToast = useTerminalStore((s) => s.pushToast);
  const [drafts, setDrafts] = useState<EditablePlanDraft[]>([]);
  const [loading, setLoading] = useState(true);
  const [savingCode, setSavingCode] = useState<string | null>(null);
  const [validationErrors, setValidationErrors] = useState<Record<string, string>>({});
  const mountedRef = useRef(true);
  const seqRef = useRef(0);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      seqRef.current += 1;
    };
  }, []);

  const loadPlans = useCallback(async () => {
    const seq = ++seqRef.current;
    setLoading(true);
    try {
      const res = await adminApi.listPlans();
      if (!mountedRef.current || seq !== seqRef.current) return;
      const sorted = [...(res.items ?? res.plans ?? [])].sort((a, b) => a.tier_rank - b.tier_rank);
      setDrafts(sorted.map(toDraft));
      setValidationErrors({});
    } catch (err) {
      if (!mountedRef.current || seq !== seqRef.current) return;
      pushToast({
        title: "加载套餐配置失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    } finally {
      if (mountedRef.current && seq === seqRef.current) setLoading(false);
    }
  }, [pushToast]);

  useEffect(() => {
    void loadPlans();
    return () => {
      seqRef.current += 1;
    };
  }, [loadPlans]);

  const updateDraft = (planCode: string, updater: (d: EditablePlanDraft) => EditablePlanDraft) => {
    setValidationErrors((prev) => {
      if (!(planCode in prev)) return prev;
      const next = { ...prev };
      delete next[planCode];
      return next;
    });
    setDrafts((prev) => prev.map((d) => (d.plan_code === planCode ? updater(d) : d)));
  };

  const handleSavePlan = async (draft: EditablePlanDraft) => {
    if (draft.plan_code === "free" && !draft.enabled) {
      pushToast({ title: "免费版基础套餐不可停用", tone: "warn" });
      return;
    }
    const parsedQuotas: Record<string, number> = {};
    for (const [k, rawVal] of Object.entries(draft.quotas)) {
      const num = parseNonNegativeInt(rawVal);
      if (num === null) {
        const msg = `${QUOTA_KEY_LABELS[k] || k} 必须为非负整数`;
        setValidationErrors((prev) => ({ ...prev, [draft.plan_code]: msg }));
        pushToast({
          title: msg,
          tone: "warn",
        });
        return;
      }
      parsedQuotas[k] = num;
    }
    setValidationErrors((prev) => {
      if (!(draft.plan_code in prev)) return prev;
      const next = { ...prev };
      delete next[draft.plan_code];
      return next;
    });

    setSavingCode(draft.plan_code);
    try {
      const updated = await adminApi.updatePlan(draft.plan_code, {
        name: draft.name.trim() || labelOf(PLAN_LABELS, draft.plan_code),
        tier_rank: draft.tier_rank,
        description: draft.description,
        quotas: parsedQuotas,
        features: draft.features,
        enabled: draft.plan_code === "free" ? true : draft.enabled,
      });
      if (!mountedRef.current) return;
      setDrafts((prev) =>
        prev.map((d) => (d.plan_code === draft.plan_code ? toDraft(updated) : d))
      );
      pushToast({ title: `已保存「${updated.name}」权益矩阵`, tone: "success" });
    } catch (err) {
      if (!mountedRef.current) return;
      pushToast({
        title: "保存套餐配置失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    } finally {
      if (mountedRef.current) setSavingCode(null);
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <p className="text-xs text-ink2">在线调整三档会员权益与限额，保存后立即同步生效并写入管理员变更审计。</p>
        <button
          type="button"
          disabled={loading}
          onClick={() => void loadPlans()}
          className="inline-flex items-center gap-1.5 rounded-md border border-hairline bg-panel px-2.5 py-1 text-xs text-ink1 hover:border-optic"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          刷新套餐
        </button>
      </div>

      {loading && drafts.length === 0 ? (
        <div className="panel-card py-12 text-center text-xs text-ink2">正在加载套餐矩阵...</div>
      ) : (
        <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
          {drafts.map((plan) => {
            const isFree = plan.plan_code === "free";
            return (
              <section key={plan.plan_code} className="panel-card flex flex-col justify-between p-4 text-xs">
                <div className="space-y-3">
                  <div className="flex items-center justify-between border-b border-hairline pb-2.5">
                    <div>
                      <div className="flex items-center gap-2">
                        <span className="text-sm font-bold text-ink1">{plan.name}</span>
                        <span className="font-mono-num rounded bg-subtle px-1.5 py-0.5 text-[10px] text-ink2">
                          {plan.plan_code}
                        </span>
                      </div>
                      <div className="font-mono-num mt-0.5 text-[10px] text-ink2">
                        档位权重：{plan.tier_rank}
                      </div>
                    </div>
                    <label className="flex items-center gap-1.5 text-[11px]">
                      <input
                        type="checkbox"
                        disabled={isFree}
                        checked={isFree ? true : plan.enabled}
                        onChange={(e) =>
                          updateDraft(plan.plan_code, (d) => ({ ...d, enabled: e.target.checked }))
                        }
                      />
                      <span className={plan.enabled ? "text-down" : "text-ink2"}>
                        {isFree ? "默认启用" : plan.enabled ? "已启用" : "已停用"}
                      </span>
                    </label>
                  </div>

                  <div className="grid grid-cols-2 gap-2">
                    <label className="space-y-1">
                      <span className="text-[11px] text-ink2">展示名称</span>
                      <input
                        value={plan.name}
                        onChange={(e) =>
                          updateDraft(plan.plan_code, (d) => ({ ...d, name: e.target.value }))
                        }
                        className="w-full rounded border border-hairline bg-subtle px-2 py-1 text-ink1"
                      />
                    </label>
                    <label className="space-y-1">
                      <span className="text-[11px] text-ink2">档位说明</span>
                      <input
                        value={plan.description}
                        onChange={(e) =>
                          updateDraft(plan.plan_code, (d) => ({ ...d, description: e.target.value }))
                        }
                        className="w-full rounded border border-hairline bg-subtle px-2 py-1 text-ink1"
                      />
                    </label>
                  </div>

                  <div className="space-y-1.5">
                    <div className="text-[11px] font-semibold text-ink2">配额上限</div>
                    <div className="grid grid-cols-2 gap-2">
                      {Object.keys(plan.quotas).map((k) => (
                        <label key={k} className="space-y-0.5">
                          <span className="block truncate text-[11px] text-ink2">
                            {QUOTA_KEY_LABELS[k] || k}
                          </span>
                          <input
                            type="number"
                            min={0}
                            step={1}
                            value={plan.quotas[k]}
                            onChange={(e) =>
                              updateDraft(plan.plan_code, (d) => ({
                                ...d,
                                quotas: { ...d.quotas, [k]: e.target.value },
                              }))
                            }
                            className="font-mono-num w-full rounded border border-hairline bg-subtle px-2 py-1 text-ink1 outline-none focus:border-optic"
                          />
                        </label>
                      ))}
                    </div>
                  </div>

                  <div className="space-y-1.5">
                    <div className="text-[11px] font-semibold text-ink2">功能开关</div>
                    <div className="grid grid-cols-2 gap-1.5">
                      {Object.keys(plan.features)
                        .filter((fk) => !isRetiredUsFeatureKey(fk))
                        .map((fk) => (
                          <label
                            key={fk}
                            className="flex items-center gap-1.5 rounded border border-hairline bg-subtle/50 px-2 py-1 text-[11px] text-ink1"
                          >
                            <input
                              type="checkbox"
                              checked={Boolean(plan.features[fk])}
                              onChange={(e) =>
                                updateDraft(plan.plan_code, (d) => ({
                                  ...d,
                                  features: { ...d.features, [fk]: e.target.checked },
                                }))
                              }
                            />
                            <span className="truncate">{FEATURE_KEY_LABELS[fk] || fk}</span>
                          </label>
                        ))}
                    </div>
                  </div>
                </div>

                <div className="mt-4 space-y-2 border-t border-hairline pt-3">
                  {validationErrors[plan.plan_code] && (
                    <div
                      role="alert"
                      className="rounded border border-up/50 bg-up/10 px-2.5 py-1.5 text-[11px] text-up"
                    >
                      {validationErrors[plan.plan_code]}
                    </div>
                  )}
                  <button
                    type="button"
                    disabled={savingCode === plan.plan_code}
                    onClick={() => void handleSavePlan(plan)}
                    className="inline-flex w-full items-center justify-center gap-1.5 rounded-md bg-optic px-3 py-1.5 font-semibold text-[var(--control-ink)] hover:opacity-90 disabled:opacity-50"
                  >
                    <Save className="h-3.5 w-3.5" />
                    {savingCode === plan.plan_code ? "保存中..." : `保存${plan.name}配置`}
                  </button>
                </div>
              </section>
            );
          })}
        </div>
      )}
    </div>
  );
}
