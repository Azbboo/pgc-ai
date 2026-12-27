"use client";

import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { useCallback, useEffect, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import { RefreshCw, Search, UserPlus } from "lucide-react";
import type { ApiAdminUserSummary } from "@pgc-ai/api-contract";
import {
  fmtDateTime,
  fmtSafeInt,
  labelOf,
  PLAN_LABELS,
  ROLE_LABELS,
  USER_STATUS_LABELS,
} from "@/components/admin/adminHelpers";
import { CreateUserDialog } from "@/components/admin/CreateUserDialog";
import { UserDetailDrawer } from "@/components/admin/UserDetailDrawer";
import { adminApi } from "@/lib/adminApi";
import { useTerminalStore } from "@/stores/useTerminalStore";

const PAGE_LIMIT = 25;

export function UsersPanel() {
  const pushToast = useTerminalStore((s) => s.pushToast);
  const searchParams = useSearchParams();

  const [q, setQ] = useState(() => searchParams?.get("q")?.trim() ?? "");
  const [status, setStatus] = useState(() => searchParams?.get("status")?.trim() ?? "");
  const [planCode, setPlanCode] = useState(() => searchParams?.get("plan_code")?.trim() ?? "");
  const [activity, setActivity] = useState(() => searchParams?.get("activity")?.trim() ?? "");
  const [role, setRole] = useState(() => searchParams?.get("role")?.trim() ?? "");
  const [offset, setOffset] = useState(0);

  const [items, setItems] = useState<ApiAdminUserSummary[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [createOpen, setCreateOpen] = useState(false);
  const [selectedUserId, setSelectedUserId] = useState<string | null>(null);
  const mountedRef = useRef(true);
  const seqRef = useRef(0);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      seqRef.current += 1;
    };
  }, []);

  const loadUsers = useCallback(async () => {
    const seq = ++seqRef.current;
    setLoading(true);
    try {
      const res = await adminApi.listUsers({
        q: q.trim() || undefined,
        status: status || undefined,
        plan_code: planCode || undefined,
        activity: activity || undefined,
        role: role || undefined,
        limit: PAGE_LIMIT,
        offset,
      });
      if (!mountedRef.current || seq !== seqRef.current) return;
      setItems(res.items ?? res.users ?? []);
      setTotal(res.total ?? 0);
    } catch (err) {
      if (!mountedRef.current || seq !== seqRef.current) return;
      pushToast({
        title: "加载用户列表失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    } finally {
      if (mountedRef.current && seq === seqRef.current) setLoading(false);
    }
  }, [activity, offset, planCode, pushToast, q, role, status]);

  useEffect(() => {
    void loadUsers();
    return () => {
      seqRef.current += 1;
    };
  }, [loadUsers]);

  const handleFilterChange = (setter: (v: string) => void, val: string) => {
    setter(val);
    setOffset(0);
  };

  const totalPages = Math.max(1, Math.ceil(total / PAGE_LIMIT));
  const currentPage = Math.floor(offset / PAGE_LIMIT) + 1;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <button
            type="button"
            disabled={loading}
            onClick={() => void loadUsers()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-hairline bg-panel px-3 py-1.5 text-xs font-medium text-ink1 hover:border-optic disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            刷新
          </button>
          <button
            type="button"
            onClick={() => setCreateOpen(true)}
            className="inline-flex items-center gap-1.5 rounded-[5px] bg-optic px-3.5 py-1.5 text-xs font-semibold text-[var(--control-ink)] hover:opacity-90"
          >
            <UserPlus className="h-3.5 w-3.5" />
            手动开户
          </button>
        </div>
      </div>

      {/* Filters */}
      <div className="panel-card grid grid-cols-1 gap-2.5 p-3 sm:grid-cols-2 lg:grid-cols-6">
        <div className="relative lg:col-span-2">
          <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-ink2" />
          <input
            value={q}
            onChange={(e) => handleFilterChange(setQ, e.target.value)}
            placeholder="搜索用户名 / 昵称 / 邮箱 / 手机"
            className="w-full rounded-md border border-hairline bg-subtle py-1.5 pl-8 pr-2.5 text-xs text-ink1 outline-none focus:border-optic"
          />
        </div>
        <PrecisionSelect
          variant="compact"
          aria-label="按账号状态筛选"
          value={status}
          onChange={(nextValue) => handleFilterChange(setStatus, nextValue)}
          options={[["", "全部状态"], ["active", "正常"], ["disabled", "已禁用"]]}
        />
        <PrecisionSelect
          variant="compact"
          aria-label="按会员套餐筛选"
          value={planCode}
          onChange={(nextValue) => handleFilterChange(setPlanCode, nextValue)}
          options={[["", "全部套餐"], ["free", "免费版"], ["pro", "专业版"], ["vip", "旗舰版"]]}
        />
        <PrecisionSelect
          variant="compact"
          aria-label="按活跃度筛选"
          value={activity}
          onChange={(nextValue) => handleFilterChange(setActivity, nextValue)}
          options={[
            ["", "全部活跃度"],
            ["online", "当前在线"],
            ["active_7d", "近7日活跃"],
            ["dormant_14d", "14日未活跃"],
            ["dormant_30d", "30日未活跃"],
          ]}
        />
        <PrecisionSelect
          variant="compact"
          aria-label="按角色筛选"
          value={role}
          onChange={(nextValue) => handleFilterChange(setRole, nextValue)}
          options={[["", "全部角色"], ["trader", "交易员"], ["admin", "管理员"]]}
        />
      </div>

      {/* Table */}
      <div className="panel-card overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-xs">
            <thead className="border-b border-hairline bg-rail text-left text-[11px] text-ink2">
              <tr>
                <th className="px-3.5 py-2.5">账号</th>
                <th className="px-3.5 py-2.5">角色</th>
                <th className="px-3.5 py-2.5">状态</th>
                <th className="px-3.5 py-2.5">会员档位</th>
                <th className="px-3.5 py-2.5">最近活跃</th>
                <th className="px-3.5 py-2.5">注册时间</th>
                <th className="px-3.5 py-2.5 text-right">详情</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-hairline/60">
              {loading && items.length === 0 ? (
                <tr>
                  <td colSpan={7} className="py-10 text-center text-ink2">正在加载用户列表...</td>
                </tr>
              ) : items.length === 0 ? (
                <tr>
                  <td colSpan={7} className="py-10 text-center text-ink2">未匹配到符合条件的用户</td>
                </tr>
              ) : (
                items.map((u) => (
                  <tr
                    key={u.user_id}
                    onClick={() => setSelectedUserId(u.user_id)}
                    className="cursor-pointer transition-colors hover:bg-subtle/60"
                  >
                    <td className="px-3.5 py-2.5">
                      <div className="flex items-center gap-2">
                        <span
                          className={`h-2 w-2 shrink-0 rounded-full ${
                            u.is_online ? "bg-down" : "bg-ink2/35"
                          }`}
                          title={u.is_online ? "在线" : "离线"}
                        />
                        <div>
                          <div className="font-semibold text-ink1">{u.display_name || u.username}</div>
                          <div className="font-mono-num text-[11px] text-ink2">@{u.username}</div>
                        </div>
                      </div>
                    </td>
                    <td className="px-3.5 py-2.5">
                      <span
                        className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                          u.role === "admin" ? "bg-gold/15 text-gold" : "bg-subtle text-ink2"
                        }`}
                      >
                        {labelOf(ROLE_LABELS, u.role)}
                      </span>
                    </td>
                    <td className="px-3.5 py-2.5">
                      <span
                        className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                          u.status === "disabled" ? "bg-up/15 text-up" : "bg-down/15 text-down"
                        }`}
                      >
                        {labelOf(USER_STATUS_LABELS, u.status)}
                      </span>
                    </td>
                    <td className="px-3.5 py-2.5">
                      <div className="text-ink1">{labelOf(PLAN_LABELS, u.plan_code)}</div>
                      {u.plan_expires_at && (
                        <div className="font-mono-num text-[10px] text-ink2">
                          至 {fmtDateTime(u.plan_expires_at, true)}
                        </div>
                      )}
                    </td>
                    <td className="font-mono-num px-3.5 py-2.5 text-[11px] text-ink2">
                      {fmtDateTime(u.last_active_at || u.last_login_at)}
                    </td>
                    <td className="font-mono-num px-3.5 py-2.5 text-[11px] text-ink2">
                      {fmtDateTime(u.created_at, true)}
                    </td>
                    <td className="px-3.5 py-2.5 text-right">
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          setSelectedUserId(u.user_id);
                        }}
                        className="rounded border border-hairline bg-panel px-2.5 py-1 text-[11px] text-optic hover:border-optic"
                      >
                        管理
                      </button>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>

        <div className="flex items-center justify-between border-t border-hairline px-4 py-2.5 text-xs text-ink2">
          <span className="font-mono-num">
            共 {fmtSafeInt(total)} 人 · 第 {currentPage} / {totalPages} 页
          </span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={offset <= 0}
              onClick={() => setOffset((p) => Math.max(0, p - PAGE_LIMIT))}
              className="rounded border border-hairline bg-subtle px-2.5 py-1 text-ink1 disabled:opacity-40"
            >
              上一页
            </button>
            <button
              type="button"
              disabled={offset + PAGE_LIMIT >= total}
              onClick={() => setOffset((p) => p + PAGE_LIMIT)}
              className="rounded border border-hairline bg-subtle px-2.5 py-1 text-ink1 disabled:opacity-40"
            >
              下一页
            </button>
          </div>
        </div>
      </div>

      <CreateUserDialog
        open={createOpen}
        onOpenChange={setCreateOpen}
        onCreated={(u) => {
          void loadUsers();
          setSelectedUserId(u.user_id);
        }}
      />

      <UserDetailDrawer
        userId={selectedUserId}
        onClose={() => setSelectedUserId(null)}
        onChanged={() => void loadUsers()}
      />
    </div>
  );
}
