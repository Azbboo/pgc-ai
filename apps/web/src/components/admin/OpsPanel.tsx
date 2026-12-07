"use client";

import { useCallback, useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import { fmtSafeInt } from "@/components/admin/adminHelpers";
import type { AdminOpsOverviewTyped } from "@/components/admin/adminTypes";
import { OpsAgentConfigCard } from "@/components/admin/OpsAgentConfigCard";
import { OpsConfigAndSyncCard } from "@/components/admin/OpsConfigAndSyncCard";
import { OpsStrategyGovCard } from "@/components/admin/OpsStrategyGovCard";
import { OpsUsUniverseCard } from "@/components/admin/OpsUsUniverseCard";
import { adminApi } from "@/lib/adminApi";
import { useTerminalStore } from "@/stores/useTerminalStore";

export function OpsPanel() {
  const pushToast = useTerminalStore((s) => s.pushToast);
  const [overview, setOverview] = useState<AdminOpsOverviewTyped | null>(null);
  const [loading, setLoading] = useState(true);

  const loadOpsOverview = useCallback(async () => {
    setLoading(true);
    try {
      const res = await adminApi.getOpsOverview();
      setOverview(res);
    } catch (err) {
      pushToast({
        title: "加载运维总览失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    } finally {
      setLoading(false);
    }
  }, [pushToast]);

  useEffect(() => {
    void loadOpsOverview();
  }, [loadOpsOverview]);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-bold text-ink1">平台数据、模型与策略运维</h1>
          <p className="text-xs text-ink2">统一管控行情同步、全局大模型密钥、注册准入开关、策略自进化审批与美股精锐池</p>
        </div>
        <div className="flex items-center gap-3">
          {overview && (
            <div className="font-mono-num hidden items-center gap-2 rounded-lg border border-hairline bg-panel px-3 py-1.5 text-[11px] text-ink2 sm:flex">
              <span>美股启用 {fmtSafeInt(overview.us_universe_enabled)}/{fmtSafeInt(overview.us_universe_total)}</span>
              <span>·</span>
              <span>生效策略 {fmtSafeInt(overview.strategy_active_versions)}</span>
              <span>·</span>
              <span>影子赛马 {fmtSafeInt(overview.strategy_shadow_versions)}</span>
            </div>
          )}
          <button
            type="button"
            disabled={loading}
            onClick={() => void loadOpsOverview()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-hairline bg-panel px-3 py-1.5 text-xs text-ink1 hover:border-optic"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            刷新运维总览
          </button>
        </div>
      </div>

      <OpsConfigAndSyncCard overview={overview} loading={loading} onRefresh={loadOpsOverview} />

      <OpsAgentConfigCard />

      <OpsStrategyGovCard onMutated={loadOpsOverview} />

      <OpsUsUniverseCard onMutated={loadOpsOverview} />
    </div>
  );
}
