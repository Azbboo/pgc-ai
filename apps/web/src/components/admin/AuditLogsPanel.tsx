"use client";

import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { useCallback, useEffect, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import { Download, Eye, RefreshCw, Search } from "lucide-react";
import {
  CATEGORY_LABELS,
  fmtDateTime,
  fmtLatencyMs,
  fmtSafeInt,
  labelOf,
  localDateTimeInputToIso,
  OUTCOME_LABELS,
  triggerBlobDownload,
} from "@/components/admin/adminHelpers";
import type { AdminAuditLogRecord } from "@/components/admin/adminTypes";
import { AuditDiffDialog } from "@/components/admin/AuditDiffDialog";
import { adminApi } from "@/lib/adminApi";
import { useTerminalStore } from "@/stores/useTerminalStore";

const LOG_LIMIT = 40;

export function AuditLogsPanel() {
  const pushToast = useTerminalStore((s) => s.pushToast);
  const searchParams = useSearchParams();
  const urlCategory = searchParams?.get("category")?.trim() ?? "";
  const urlAction = searchParams?.get("action")?.trim() ?? "";
  const urlActor = searchParams?.get("actor")?.trim() ?? "";
  const urlTargetUserId =
    searchParams?.get("target_user_id")?.trim() || searchParams?.get("user_id")?.trim() || "";
  const urlOutcome = searchParams?.get("outcome")?.trim() ?? "";
  const urlQ = searchParams?.get("q")?.trim() ?? "";

  const [category, setCategory] = useState(urlCategory);
  const [action, setAction] = useState(urlAction);
  const [actor, setActor] = useState(urlActor);
  const [targetUserId, setTargetUserId] = useState(urlTargetUserId);
  const [outcome, setOutcome] = useState(urlOutcome);
  const [q, setQ] = useState(urlQ);
  const [startAt, setStartAt] = useState("");
  const [endAt, setEndAt] = useState("");
  const [offset, setOffset] = useState(0);

  const [items, setItems] = useState<AdminAuditLogRecord[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [exporting, setExporting] = useState(false);
  const [inspectLog, setInspectLog] = useState<AdminAuditLogRecord | null>(null);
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
    if (urlCategory) setCategory(urlCategory);
    if (urlAction) setAction(urlAction);
    if (urlActor) setActor(urlActor);
    if (urlTargetUserId) setTargetUserId(urlTargetUserId);
    if (urlOutcome) setOutcome(urlOutcome);
    if (urlQ) setQ(urlQ);
  }, [urlAction, urlActor, urlCategory, urlOutcome, urlQ, urlTargetUserId]);

  const buildFilterParams = useCallback(
    () => ({
      category: category || undefined,
      action: action.trim() || undefined,
      actor: actor.trim() || undefined,
      target_user_id: targetUserId.trim() || undefined,
      outcome: outcome || undefined,
      q: q.trim() || undefined,
      start_at: localDateTimeInputToIso(startAt) ?? undefined,
      end_at: localDateTimeInputToIso(endAt) ?? undefined,
    }),
    [action, actor, category, endAt, outcome, q, startAt, targetUserId]
  );

  const loadLogs = useCallback(async () => {
    const seq = ++seqRef.current;
    setLoading(true);
    try {
      const res = await adminApi.listLogs({
        ...buildFilterParams(),
        limit: LOG_LIMIT,
        offset,
      });
      if (!mountedRef.current || seq !== seqRef.current) return;
      setItems(res.items ?? res.logs ?? []);
      setTotal(res.total ?? 0);
    } catch (err) {
      if (!mountedRef.current || seq !== seqRef.current) return;
      pushToast({
        title: "加载审计日志失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    } finally {
      if (mountedRef.current && seq === seqRef.current) setLoading(false);
    }
  }, [buildFilterParams, offset, pushToast]);

  useEffect(() => {
    void loadLogs();
    return () => {
      seqRef.current += 1;
    };
  }, [loadLogs]);

  const handleExportCsv = async () => {
    setExporting(true);
    try {
      const { blob, filename } = await adminApi.exportLogsCsv({
        ...buildFilterParams(),
        limit: 5000,
      });
      if (!mountedRef.current) return;
      triggerBlobDownload(blob, filename);
      pushToast({ title: `已导出审计日志：${filename}`, tone: "success" });
    } catch (err) {
      if (!mountedRef.current) return;
      pushToast({
        title: "导出 CSV 失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    } finally {
      if (mountedRef.current) setExporting(false);
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <button
            type="button"
            disabled={loading}
            onClick={() => void loadLogs()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-hairline bg-panel px-3 py-1.5 text-xs font-medium text-ink1 hover:border-optic"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            刷新
          </button>
          <button
            type="button"
            disabled={exporting}
            onClick={() => void handleExportCsv()}
            className="inline-flex items-center gap-1.5 rounded-[5px] bg-optic px-3.5 py-1.5 text-xs font-semibold text-[var(--control-ink)] hover:opacity-90 disabled:opacity-50"
          >
            <Download className="h-3.5 w-3.5" />
            {exporting ? "导出中..." : "导出 CSV"}
          </button>
        </div>
      </div>

      {/* Filters */}
      <div className="panel-card grid grid-cols-1 gap-2.5 p-3 sm:grid-cols-2 lg:grid-cols-4">
        <PrecisionSelect
          variant="compact"
          aria-label="日志分类筛选"
          value={category}
          onChange={(nextValue) => {
            setCategory(nextValue);
            setOffset(0);
          }}
          options={[["", "全部分类"], ["auth", "认证安全"], ["user_action", "用户操作"], ["admin_action", "管理审计"]]}
        />

        <PrecisionSelect
          variant="compact"
          aria-label="结果状态筛选"
          value={outcome}
          onChange={(nextValue) => {
            setOutcome(nextValue);
            setOffset(0);
          }}
          options={[
            ["", "全部结果"],
            ["SUCCESS", "成功"],
            ["FAILED", "失败"],
            ["DENIED", "已拒绝"],
            ["RATE_LIMITED", "触发限流"],
          ]}
        />

        <input
          value={action}
          onChange={(e) => {
            setAction(e.target.value);
            setOffset(0);
          }}
          placeholder="精确动作（如 plan_update）"
          className="font-mono-num rounded-md border border-hairline bg-subtle px-2.5 py-1.5 text-xs text-ink1"
        />

        <input
          value={actor}
          onChange={(e) => {
            setActor(e.target.value);
            setOffset(0);
          }}
          placeholder="操作人用户名或标识"
          className="rounded-md border border-hairline bg-subtle px-2.5 py-1.5 text-xs text-ink1"
        />

        <input
          value={targetUserId}
          onChange={(e) => {
            setTargetUserId(e.target.value);
            setOffset(0);
          }}
          placeholder="目标用户标识"
          className="font-mono-num rounded-md border border-hairline bg-subtle px-2.5 py-1.5 text-xs text-ink1"
        />

        <div className="relative">
          <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-ink2" />
          <input
            value={q}
            onChange={(e) => {
              setQ(e.target.value);
              setOffset(0);
            }}
            placeholder="全文关键字检索"
            className="w-full rounded-md border border-hairline bg-subtle py-1.5 pl-8 pr-2.5 text-xs text-ink1"
          />
        </div>

        <input
          type="datetime-local"
          aria-label="起始时间"
          value={startAt}
          onChange={(e) => {
            setStartAt(e.target.value);
            setOffset(0);
          }}
          className="font-mono-num rounded-md border border-hairline bg-subtle px-2 py-1.5 text-[11px] text-ink1"
        />

        <input
          type="datetime-local"
          aria-label="截止时间"
          value={endAt}
          onChange={(e) => {
            setEndAt(e.target.value);
            setOffset(0);
          }}
          className="font-mono-num rounded-md border border-hairline bg-subtle px-2 py-1.5 text-[11px] text-ink1"
        />
      </div>

      {/* Table */}
      <div className="panel-card overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-xs">
            <thead className="border-b border-hairline bg-rail text-left text-[11px] text-ink2">
              <tr>
                <th className="px-3 py-2.5">时间</th>
                <th className="px-3 py-2.5">分类</th>
                <th className="px-3 py-2.5">动作</th>
                <th className="px-3 py-2.5">操作人</th>
                <th className="px-3 py-2.5">目标 / 资源</th>
                <th className="px-3 py-2.5">结果</th>
                <th className="px-3 py-2.5">耗时 / 来源</th>
                <th className="px-3 py-2.5 text-right">对比</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-hairline/60">
              {items.length === 0 ? (
                <tr>
                  <td colSpan={8} className="py-10 text-center text-ink2">
                    {loading ? "正在查询审计日志..." : "暂无匹配的审计记录"}
                  </td>
                </tr>
              ) : (
                items.map((row) => {
                  const hasDiff = Boolean(row.before_json || row.after_json || row.detail_json);
                  return (
                    <tr key={row.log_id} className="hover:bg-subtle/50">
                      <td className="font-mono-num whitespace-nowrap px-3 py-2 text-[11px] text-ink2">
                        {fmtDateTime(row.created_at)}
                      </td>
                      <td className="px-3 py-2">
                        <span
                          className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                            row.category === "admin_action"
                              ? "bg-gold/15 text-gold"
                              : row.category === "auth"
                              ? "bg-optic/15 text-optic"
                              : "bg-subtle text-ink2"
                          }`}
                        >
                          {labelOf(CATEGORY_LABELS, row.category)}
                        </span>
                      </td>
                      <td className="font-mono-num px-3 py-2 font-medium text-ink1">{row.action}</td>
                      <td className="px-3 py-2 text-ink1">{row.actor_username || row.actor_user_id || "匿名"}</td>
                      <td className="font-mono-num px-3 py-2 text-[11px] text-ink2">
                        {row.target_user_id || row.resource_id || "--"}
                      </td>
                      <td className="px-3 py-2">
                        <span
                          className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                            row.outcome === "SUCCESS"
                              ? "bg-down/15 text-down"
                              : row.outcome === "RATE_LIMITED"
                              ? "bg-gold/15 text-gold"
                              : "bg-up/15 text-up"
                          }`}
                        >
                          {labelOf(OUTCOME_LABELS, row.outcome)}
                        </span>
                      </td>
                      <td className="font-mono-num px-3 py-2 text-[11px] text-ink2">
                        {fmtLatencyMs(row.latency_ms)} · {row.ip_address || "--"}
                      </td>
                      <td className="px-3 py-2 text-right">
                        <button
                          type="button"
                          onClick={() => setInspectLog(row)}
                          className={`inline-flex items-center gap-1 rounded border px-2 py-0.5 text-[11px] ${
                            hasDiff
                              ? "border-optic/50 bg-optic/10 text-optic"
                              : "border-hairline bg-panel text-ink2"
                          }`}
                        >
                          <Eye className="h-3 w-3" />
                          详情
                        </button>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>

        <div className="flex items-center justify-between border-t border-hairline px-4 py-2.5 text-xs text-ink2">
          <span className="font-mono-num">共 {fmtSafeInt(total)} 条日志</span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={offset <= 0}
              onClick={() => setOffset((p) => Math.max(0, p - LOG_LIMIT))}
              className="rounded border border-hairline bg-subtle px-2.5 py-1 text-ink1 disabled:opacity-40"
            >
              上一页
            </button>
            <button
              type="button"
              disabled={offset + LOG_LIMIT >= total}
              onClick={() => setOffset((p) => p + LOG_LIMIT)}
              className="rounded border border-hairline bg-subtle px-2.5 py-1 text-ink1 disabled:opacity-40"
            >
              下一页
            </button>
          </div>
        </div>
      </div>

      <AuditDiffDialog log={inspectLog} onClose={() => setInspectLog(null)} />
    </div>
  );
}
