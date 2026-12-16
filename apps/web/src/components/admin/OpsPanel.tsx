"use client";

import { useCallback, useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import type { AdminOpsOverviewTyped } from "./adminTypes";
import { OpsConfigAndSyncCard } from "./OpsConfigAndSyncCard";
import { OpsBarrageCard } from "./OpsBarrageCard";
import { OpsHealthAlertsCard } from "./OpsHealthAlertsCard";
import { OpsClientErrorsCard } from "./OpsClientErrorsCard";
import { adminApi } from "@/lib/adminApi";

export function OpsPanel({ section = "access" }: { section?: "access" | "sync" | "model" } = {}) {
  const [overview, setOverview] = useState<AdminOpsOverviewTyped | null>(null);
  const [error, setError] = useState(false);
  const [loading, setLoading] = useState(true);
  const load = useCallback(async () => {
    setError(false);
    setLoading(true);
    try {
      setOverview(await adminApi.getOpsOverview());
    } catch {
      setError(true);
    } finally {
      setLoading(false);
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);
  return (
    <div className="space-y-3">
      {error && (
        <p role="alert" className="flex items-center gap-3 text-sm text-gold">
          设置读取失败，刷新后再操作。
          <button className="desk-button" onClick={load}>
            <RefreshCw size={14} />
            重试
          </button>
        </p>
      )}
      {section === "access" && (
        <>
          <OpsHealthAlertsCard />
          <OpsClientErrorsCard />
          <OpsBarrageCard />
        </>
      )}
      <OpsConfigAndSyncCard
        section={section}
        overview={overview}
        loading={loading || error}
        onRefresh={load}
      />
    </div>
  );
}
