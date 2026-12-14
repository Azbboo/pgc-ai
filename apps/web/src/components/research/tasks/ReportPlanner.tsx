"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ListChecks } from "lucide-react";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { request } from "@/lib/httpClient";
import type { Journal } from "@/components/trade/journal";
import { usePlanReports } from "@/components/trade/PlanStudies";
import { PlanButton } from "@/components/trade/PlanDialog";
import type { Report } from "./model";

export function ReportPlanner({ report }: { report: Report }) {
  const [expanded, setExpanded] = useState(false);
  const [origin, setOrigin] = useState("");
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const token = useAuthStore((s) => s.accessToken);
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch);
  const symbol = report.scope.symbols.length === 1 ? report.scope.symbols[0] : "";
  const enabled = !!symbol && !!owner && !!token && !hidden && expanded;
  const plans = useQuery({
    queryKey: ["trade-journal", owner, "actual"],
    enabled,
    staleTime: 0,
    gcTime: 0,
    retry: false,
    queryFn: ({ signal }) => request<Journal>("/user/trades?account=actual", { signal, token }),
  });
  const study = usePlanReports(symbol, enabled, report);
  if (!symbol || hidden || !owner) return null;
  const options = plans.data?.plans.filter((p) => p.symbol === symbol) ?? [];
  const prior = options.find((p) => p.id === origin);
  const source = study.data?.[0];
  return (
    <div className="space-y-2">
      <button
        className="desk-button !text-optic"
        aria-expanded={expanded}
        onClick={() => setExpanded(!expanded)}
      >
        <ListChecks size={15} /> {expanded ? "收起预案" : "用这版报告拟定预案"}
      </button>
      {expanded && (
        <div className="grid gap-2 rounded-xl bg-subtle p-3 text-xs leading-5">
          {plans.isError || study.isError ? (
            <button
              className="text-gold"
              onClick={() => {
                void study.refetch();
                void plans.refetch();
              }}
            >
              无法取得原报告或计划，重试
            </button>
          ) : plans.isPending || !source ? (
            <p>核对同股计划…</p>
          ) : (
            <>
              <p>将报告结论、反证和资料缺口带入草稿。确认前不会改动计划。</p>
              {!!options.length && (
                <label className="grid min-w-0 gap-1 text-ink2">
                  写入方式
                  <select
                    className="min-w-0 max-w-full rounded-lg bg-panel p-2 text-ink1"
                    value={origin}
                    onChange={(e) => setOrigin(e.target.value)}
                  >
                    <option value="">选择原计划或另建一份</option>
                    {options.map((p, i) => (
                      <option key={p.id} value={p.id}>
                        {i + 1} · {p.source} · {p.goal.slice(0, 32)}
                        {!p.book && "（保留原件）"}
                      </option>
                    ))}
                    <option value="new">新建独立预案</option>
                  </select>
                </label>
              )}
              {(!options.length || prior || origin === "new") && (
                <PlanButton plan={prior} symbol={symbol} report={source}>
                  编辑建议草稿
                </PlanButton>
              )}
            </>
          )}
        </div>
      )}
    </div>
  );
}
