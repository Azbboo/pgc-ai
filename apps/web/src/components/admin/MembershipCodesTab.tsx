"use client";

import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { useCallback, useEffect, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import * as Dialog from "@/components/shared/ControlledDialog";
import { Ban, Plus, RefreshCw } from "lucide-react";
import type { ApiAdminCodeItem } from "@pgc-ai/api-contract";
import {
  CODE_STATUS_LABELS,
  CODE_TYPE_LABELS,
  fmtDateTime,
  fmtSafeInt,
  labelOf,
  PLAN_LABELS,
} from "@/components/admin/adminHelpers";
import type { AdminBatchCodeCreateTyped } from "@/components/admin/adminTypes";
import { MembershipCodeBatchDialogs } from "@/components/admin/MembershipCodeBatchDialogs";
import { adminApi } from "@/lib/adminApi";
import { useTerminalStore } from "@/stores/useTerminalStore";

const CODE_LIMIT = 30;

export function MembershipCodesTab() {
  const pushToast = useTerminalStore((s) => s.pushToast);
  const searchParams = useSearchParams();

  const [codeType, setCodeType] = useState(() => searchParams?.get("code_type")?.trim() ?? "");
  const [status, setStatus] = useState(() => searchParams?.get("status")?.trim() ?? "");
  const [batchNo, setBatchNo] = useState(() => searchParams?.get("batch_no")?.trim() ?? "");
  const [q, setQ] = useState(() => searchParams?.get("q")?.trim() ?? "");
  const [offset, setOffset] = useState(0);

  const [items, setItems] = useState<ApiAdminCodeItem[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);

  const [batchModalOpen, setBatchModalOpen] = useState(false);
  const [createdResult, setCreatedResult] = useState<AdminBatchCodeCreateTyped | null>(null);
  const [voidTarget, setVoidTarget] = useState<ApiAdminCodeItem | null>(null);
  const [voiding, setVoiding] = useState(false);
  const mountedRef = useRef(true);
  const seqRef = useRef(0);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      seqRef.current += 1;
    };
  }, []);

  const loadCodes = useCallback(async () => {
    const seq = ++seqRef.current;
    setLoading(true);
    try {
      const res = await adminApi.listCodes({
        code_type: codeType || undefined,
        status: status || undefined,
        batch_no: batchNo.trim() || undefined,
        q: q.trim() || undefined,
        limit: CODE_LIMIT,
        offset,
      });
      if (!mountedRef.current || seq !== seqRef.current) return;
      setItems(res.items ?? res.codes ?? []);
      setTotal(res.total ?? 0);
    } catch (err) {
      if (!mountedRef.current || seq !== seqRef.current) return;
      pushToast({
        title: "加载卡密列表失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    } finally {
      if (mountedRef.current && seq === seqRef.current) setLoading(false);
    }
  }, [batchNo, codeType, offset, pushToast, q, status]);

  useEffect(() => {
    void loadCodes();
    return () => {
      seqRef.current += 1;
    };
  }, [loadCodes]);

  const handleConfirmVoid = async () => {
    if (!voidTarget) return;
    setVoiding(true);
    try {
      await adminApi.voidCode(voidTarget.code_id);
      if (!mountedRef.current) return;
      pushToast({ title: `已作废卡密 ${voidTarget.code_display || voidTarget.code_id}`, tone: "info" });
      setVoidTarget(null);
      await loadCodes();
    } catch (err) {
      if (!mountedRef.current) return;
      pushToast({
        title: "作废失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    } finally {
      if (mountedRef.current) setVoiding(false);
    }
  };

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="grid flex-1 grid-cols-1 gap-2 sm:grid-cols-4">
          <PrecisionSelect
            variant="compact"
            aria-label="筛选码类型"
            value={codeType}
            onChange={(nextValue) => {
              setCodeType(nextValue);
              setOffset(0);
            }}
            options={[["", "全部类型"], ["MEMBERSHIP", "会员激活码"], ["INVITE", "注册邀请码"]]}
          />
          <PrecisionSelect
            variant="compact"
            aria-label="筛选码状态"
            value={status}
            onChange={(nextValue) => {
              setStatus(nextValue);
              setOffset(0);
            }}
            options={[["", "全部状态"], ["ACTIVE", "可用"], ["USED", "已核销"], ["EXPIRED", "已过期"], ["VOID", "已作废"]]}
          />
          <input
            value={batchNo}
            onChange={(e) => {
              setBatchNo(e.target.value);
              setOffset(0);
            }}
            placeholder="批次号筛选"
            className="font-mono-num rounded-md border border-hairline bg-panel px-2.5 py-1.5 text-xs text-ink1"
          />
          <input
            value={q}
            onChange={(e) => {
              setQ(e.target.value);
              setOffset(0);
            }}
            placeholder="前缀或备注关键字"
            className="rounded-md border border-hairline bg-panel px-2.5 py-1.5 text-xs text-ink1"
          />
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            disabled={loading}
            onClick={() => void loadCodes()}
            className="inline-flex items-center gap-1 rounded-md border border-hairline bg-panel px-2.5 py-1.5 text-xs text-ink1 hover:border-optic"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            刷新
          </button>
          <button
            type="button"
            onClick={() => setBatchModalOpen(true)}
            className="inline-flex items-center gap-1 rounded-md bg-optic px-3 py-1.5 text-xs font-semibold text-[var(--control-ink)] hover:opacity-90"
          >
            <Plus className="h-3.5 w-3.5" />
            批量生成卡密
          </button>
        </div>
      </div>

      <div className="panel-card overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-xs">
            <thead className="border-b border-hairline bg-rail text-left text-[11px] text-ink2">
              <tr>
                <th className="px-3 py-2">脱敏码</th>
                <th className="px-3 py-2">类型</th>
                <th className="px-3 py-2">绑定套餐/天数</th>
                <th className="px-3 py-2">批次</th>
                <th className="px-3 py-2">核销进度</th>
                <th className="px-3 py-2">状态</th>
                <th className="px-3 py-2">过期时间</th>
                <th className="px-3 py-2 text-right">操作</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-hairline/60">
              {items.length === 0 ? (
                <tr>
                  <td colSpan={8} className="py-8 text-center text-ink2">
                    {loading ? "正在加载卡密..." : "暂无符合条件的卡密记录"}
                  </td>
                </tr>
              ) : (
                items.map((item) => {
                  const cannotVoid = item.status === "USED" || item.status === "VOID";
                  return (
                    <tr key={item.code_id}>
                      <td className="font-mono-num px-3 py-2 font-semibold text-ink1">
                        {item.code_display || item.code_prefix || "--"}
                      </td>
                      <td className="px-3 py-2 text-ink2">{labelOf(CODE_TYPE_LABELS, item.code_type)}</td>
                      <td className="px-3 py-2 text-ink1">
                        {item.code_type === "MEMBERSHIP"
                          ? `${labelOf(PLAN_LABELS, item.plan_code)} · ${fmtSafeInt(item.duration_days)}天`
                          : "注册准入"}
                      </td>
                      <td className="font-mono-num px-3 py-2 text-[11px] text-ink2">{item.batch_no || "--"}</td>
                      <td className="font-mono-num px-3 py-2 text-ink1">
                        {fmtSafeInt(item.used_count)} / {fmtSafeInt(item.max_uses, "1")}
                      </td>
                      <td className="px-3 py-2">
                        <span
                          className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                            item.status === "ACTIVE"
                              ? "bg-down/15 text-down"
                              : item.status === "VOID" || item.status === "EXPIRED"
                              ? "bg-up/15 text-up"
                              : "bg-subtle text-ink2"
                          }`}
                        >
                          {labelOf(CODE_STATUS_LABELS, item.status)}
                        </span>
                      </td>
                      <td className="font-mono-num px-3 py-2 text-[11px] text-ink2">
                        {item.expires_at ? fmtDateTime(item.expires_at, true) : "长期"}
                      </td>
                      <td className="px-3 py-2 text-right">
                        <button
                          type="button"
                          disabled={cannotVoid}
                          onClick={() => setVoidTarget(item)}
                          className="inline-flex items-center gap-1 rounded border border-up/40 bg-up/10 px-2 py-0.5 text-[11px] text-up hover:bg-up/20 disabled:cursor-not-allowed disabled:opacity-40"
                        >
                          <Ban className="h-3 w-3" />
                          作废
                        </button>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
        <div className="flex items-center justify-between border-t border-hairline px-4 py-2 text-xs text-ink2">
          <span className="font-mono-num">共 {fmtSafeInt(total)} 条</span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={offset <= 0}
              onClick={() => setOffset((p) => Math.max(0, p - CODE_LIMIT))}
              className="rounded border border-hairline bg-subtle px-2.5 py-1 text-ink1 disabled:opacity-40"
            >
              上一页
            </button>
            <button
              type="button"
              disabled={offset + CODE_LIMIT >= total}
              onClick={() => setOffset((p) => p + CODE_LIMIT)}
              className="rounded border border-hairline bg-subtle px-2.5 py-1 text-ink1 disabled:opacity-40"
            >
              下一页
            </button>
          </div>
        </div>
      </div>

      <MembershipCodeBatchDialogs
        batchModalOpen={batchModalOpen}
        onBatchModalOpenChange={setBatchModalOpen}
        createdResult={createdResult}
        onCloseCreatedResult={() => setCreatedResult(null)}
        onBatchCreated={async (res) => {
          setCreatedResult(res);
          await loadCodes();
        }}
      />

      <Dialog.Root open={voidTarget !== null} onOpenChange={(o) => !o && setVoidTarget(null)}>
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 z-50 bg-black/65 backdrop-blur-sm" />
          <Dialog.Content className="fixed left-1/2 top-1/2 z-[60] w-[92vw] max-w-sm -translate-x-1/2 -translate-y-1/2 rounded-xl border border-hairline bg-panel p-5 text-xs shadow-2xl outline-none">
            <Dialog.Title className="text-sm font-bold text-ink1">确认作废卡密</Dialog.Title>
            <p className="mt-2 text-ink2">
              确定要作废 <b className="font-mono-num text-ink1">{voidTarget?.code_display}</b> 吗？作废后不可恢复核销。
            </p>
            <div className="mt-4 flex justify-end gap-2">
              <button type="button" onClick={() => setVoidTarget(null)} className="rounded-md border border-hairline bg-subtle px-3 py-1.5 text-ink2">取消</button>
              <button type="button" disabled={voiding} onClick={() => void handleConfirmVoid()} className="rounded-md bg-up px-4 py-1.5 font-semibold text-white">
                {voiding ? "作废中..." : "确认作废"}
              </button>
            </div>
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
    </div>
  );
}
