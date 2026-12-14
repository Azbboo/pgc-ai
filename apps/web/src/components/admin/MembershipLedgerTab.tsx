"use client";

import { useCallback, useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import { fmtDateTime, fmtSafeInt, labelOf, PLAN_LABELS } from "@/components/admin/adminHelpers";
import type { AdminMembershipLedgerRecord } from "@/components/admin/adminTypes";
import { adminApi } from "@/lib/adminApi";
import { useTerminalStore } from "@/stores/useTerminalStore";

const LEDGER_LIMIT = 30;

const labels: Record<string, string> = {
  TRIAL: "注册体验",
  ADMIN_GRANT: "管理员授权",
  CODE_REDEEM: "兑换码",
  SYSTEM: "系统默认",
  PAYMENT: "历史订单",
  QUEUE: "到期接续",
  REDEEM: "会员兑换",
  GRANT: "开通授权",
  EXTEND: "续期",
  UPGRADE: "升级",
  DOWNGRADE: "降级",
  REVOKE: "撤销",
};

export function MembershipLedgerTab() {
  const pushToast = useTerminalStore((s) => s.pushToast);

  const [userId, setUserId] = useState("");
  const [source, setSource] = useState("");
  const [action, setAction] = useState("");
  const [offset, setOffset] = useState(0);

  const [items, setItems] = useState<AdminMembershipLedgerRecord[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);

  const loadLedger = useCallback(async () => {
    setLoading(true);
    try {
      const res = await adminApi.listLedger({
        user_id: userId.trim() || undefined,
        source: source || undefined,
        action: action || undefined,
        limit: LEDGER_LIMIT,
        offset,
      });
      setItems(res.items ?? res.ledger ?? []);
      setTotal(res.total ?? 0);
    } catch (err) {
      pushToast({
        title: "加载会员变动台账失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    } finally {
      setLoading(false);
    }
  }, [action, offset, pushToast, source, userId]);

  useEffect(() => {
    void loadLedger();
  }, [loadLedger]);

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="grid flex-1 grid-cols-1 gap-2 sm:grid-cols-3">
          <input
            value={userId}
            onChange={(e) => {
              setUserId(e.target.value);
              setOffset(0);
            }}
            placeholder="按用户标识精确筛选"
            className="font-mono-num rounded-md border border-hairline bg-panel px-2.5 py-1.5 text-xs text-ink1"
          />
          <select
            aria-label="按变动来源筛选"
            value={source}
            onChange={(e) => {
              setSource(e.target.value);
              setOffset(0);
            }}
            className="rounded-md border border-hairline bg-panel px-2.5 py-1.5 text-xs text-ink1"
          >
            <option value="">全部来源</option>
            <option value="ADMIN_GRANT">管理员授权</option>
            <option value="CODE_REDEEM">卡密兑换</option>
            <option value="TRIAL">注册体验</option>
            <option value="SYSTEM">系统默认</option>
          </select>
          <select
            aria-label="按变动动作筛选"
            value={action}
            onChange={(e) => {
              setAction(e.target.value);
              setOffset(0);
            }}
            className="rounded-md border border-hairline bg-panel px-2.5 py-1.5 text-xs text-ink1"
          >
            <option value="">全部动作</option>
            <option value="TRIAL">注册体验</option>
            <option value="QUEUE">到期接续</option>
            <option value="REDEEM">会员兑换</option>
            <option value="GRANT">开通授权</option>
            <option value="EXTEND">顺延到期</option>
            <option value="UPGRADE">升级套餐</option>
            <option value="DOWNGRADE">降级套餐</option>
            <option value="REVOKE">撤销</option>
          </select>
        </div>
        <button
          type="button"
          disabled={loading}
          onClick={() => void loadLedger()}
          className="inline-flex items-center gap-1 rounded-md border border-hairline bg-panel px-3 py-1.5 text-xs text-ink1 hover:border-optic"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          刷新台账
        </button>
      </div>

      <div className="panel-card overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-xs">
            <thead className="border-b border-hairline bg-rail text-left text-[11px] text-ink2">
              <tr>
                <th className="px-3 py-2">用户</th>
                <th className="px-3 py-2">动作</th>
                <th className="px-3 py-2">套餐变更</th>
                <th className="px-3 py-2">变动天数</th>
                <th className="px-3 py-2">来源</th>
                <th className="px-3 py-2">操作人</th>
                <th className="px-3 py-2">备注</th>
                <th className="px-3 py-2">时间</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-hairline/60">
              {items.length === 0 ? (
                <tr>
                  <td colSpan={8} className="py-8 text-center text-ink2">
                    {loading ? "正在加载台账..." : "暂无会员变动台账记录"}
                  </td>
                </tr>
              ) : (
                items.map((row) => (
                  <tr key={row.ledger_id}>
                    <td className="px-3 py-2">
                      <div className="font-semibold text-ink1">
                        {row.username || row.user_id.slice(0, 10)}
                      </div>
                      <div className="font-mono-num text-[10px] text-ink2">{row.user_id.slice(0, 12)}</div>
                    </td>
                    <td className="font-mono-num px-3 py-2 text-ink1">{labels[row.action] || "其他"}</td>
                    <td className="px-3 py-2 text-ink1">
                      {labelOf(PLAN_LABELS, row.from_plan || "free")} → {labelOf(PLAN_LABELS, row.to_plan)}
                    </td>
                    <td className="font-mono-num px-3 py-2 text-ink1">
                      {row.delta_days != null ? `${row.delta_days} 天` : "--"}
                    </td>
                    <td className="px-3 py-2 text-ink2">{labels[row.source || ""] || "其他"}</td>
                    <td className="px-3 py-2 text-ink2">{row.operator_username || "系统"}</td>
                    <td className="px-3 py-2 text-ink2">{row.note || "--"}</td>
                    <td className="font-mono-num px-3 py-2 text-[11px] text-ink2">
                      {fmtDateTime(row.created_at)}
                    </td>
                  </tr>
                ))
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
              onClick={() => setOffset((p) => Math.max(0, p - LEDGER_LIMIT))}
              className="rounded border border-hairline bg-subtle px-2.5 py-1 text-ink1 disabled:opacity-40"
            >
              上一页
            </button>
            <button
              type="button"
              disabled={offset + LEDGER_LIMIT >= total}
              onClick={() => setOffset((p) => p + LEDGER_LIMIT)}
              className="rounded border border-hairline bg-subtle px-2.5 py-1 text-ink1 disabled:opacity-40"
            >
              下一页
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
