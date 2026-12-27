"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { RefreshCw } from "lucide-react";
import type { AdminOpsOverviewTyped } from "./adminTypes";
import { OpsConfigAndSyncCard } from "./OpsConfigAndSyncCard";
import { OpsHealthAlertsCard } from "./OpsHealthAlertsCard";
import { OpsClientErrorsCard } from "./OpsClientErrorsCard";
import { adminApi } from "@/lib/adminApi";

export function OpsPanel({ section = "access" }: { section?: "access" | "sync" | "model" } = {}) {
  const [overview, setOverview] = useState<AdminOpsOverviewTyped | null>(null);
  const [error, setError] = useState(false);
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

  const load = useCallback(async () => {
    const seq = ++seqRef.current;
    setError(false);
    setLoading(true);
    try {
      const res = await adminApi.getOpsOverview();
      if (!mountedRef.current || seq !== seqRef.current) return;
      setOverview(res);
    } catch {
      if (!mountedRef.current || seq !== seqRef.current) return;
      setError(true);
    } finally {
      if (mountedRef.current && seq === seqRef.current) setLoading(false);
    }
  }, []);
  useEffect(() => {
    void load();
    return () => {
      seqRef.current += 1;
    };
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
