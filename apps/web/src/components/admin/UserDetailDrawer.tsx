"use client";

import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { useCallback, useEffect, useRef, useState } from "react";
import * as Dialog from "@/components/shared/ControlledDialog";
import { Crown, KeyRound, LogOut, MonitorSmartphone, RefreshCw, ShieldBan, SlidersHorizontal, X } from "lucide-react";
import {
  CATEGORY_LABELS,
  fmtDateTime,
  fmtSafeInt,
  labelOf,
  OUTCOME_LABELS,
  PLAN_LABELS,
  QUOTA_KEY_LABELS,
  USER_STATUS_LABELS,
} from "@/components/admin/adminHelpers";
import type { AdminUserDetailTyped } from "@/components/admin/adminTypes";
import { UserDetailActionModals, type UserActionModalMode } from "@/components/admin/UserDetailActionModals";
import { adminApi } from "@/lib/adminApi";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";

interface UserDetailDrawerProps {
  userId: string | null;
  onClose: () => void;
  onChanged: () => void;
}

export function UserDetailDrawer({ userId, onClose, onChanged }: UserDetailDrawerProps) {
  const currentAdminId = useAuthStore((s) => s.authUser?.user_id);
  const pushToast = useTerminalStore((s) => s.pushToast);

  const [detail, setDetail] = useState<AdminUserDetailTyped | null>(null);
  const [loading, setLoading] = useState(false);
  const [savingPatch, setSavingPatch] = useState(false);
  const [kickingSid, setKickingSid] = useState<string | null>(null);
  const [actionMode, setActionMode] = useState<UserActionModalMode>(null);

  const [editDisplayName, setEditDisplayName] = useState("");
  const [editEmail, setEditEmail] = useState("");
  const [editPhone, setEditPhone] = useState("");
  const [editRole, setEditRole] = useState<"trader" | "admin">("trader");
  const [isTest, setIsTest] = useState(false);
  const [editNote, setEditNote] = useState("");
  const mountedRef = useRef(true);
  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const loadDetail = useCallback(async () => {
    if (!userId || !mountedRef.current) return;
    setLoading(true);
    try {
      const res = await adminApi.getUserDetail(userId);
      if (!mountedRef.current) return;
      setDetail(res);
      setEditDisplayName(res.display_name || "");
      setEditEmail(res.email || "");
      setEditPhone(res.phone || "");
      setEditRole(res.role === "admin" ? "admin" : "trader");
      setIsTest(Boolean(res.is_test));
      setEditNote(res.admin_note || "");
    } catch (err) {
      if (!mountedRef.current) return;
      pushToast({
        title: "加载用户详情失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    } finally {
      if (mountedRef.current) setLoading(false);
    }
  }, [pushToast, userId]);

  useEffect(() => {
    setActionMode(null);
  }, [userId]);

  useEffect(() => {
    if (userId) {
      void loadDetail();
    } else {
      setDetail(null);
    }
  }, [userId, loadDetail]);

  const isSelf = Boolean(detail && currentAdminId && detail.user_id === currentAdminId);

  const handleSaveProfile = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!detail) return;
    setSavingPatch(true);
    try {
      await adminApi.patchUser(detail.user_id, {
        display_name: editDisplayName.trim(),
        email: editEmail.trim() || null,
        phone: editPhone.trim() || null,
        role: isSelf ? "admin" : editRole,
        admin_note: editNote,
        is_test: isTest === Boolean(detail.is_test) ? undefined : isTest,
      });
      if (!mountedRef.current) return;
      pushToast({ title: `已更新 ${detail.username} 资料`, tone: "success" });
      await loadDetail();
      if (mountedRef.current) onChanged();
    } catch (err) {
      if (!mountedRef.current) return;
      pushToast({
        title: "保存资料失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    } finally {
      if (mountedRef.current) setSavingPatch(false);
    }
  };

  const handleKickSession = async (sid: string) => {
    if (!detail) return;
    setKickingSid(sid);
    try {
      await adminApi.kickSession(detail.user_id, sid);
      if (!mountedRef.current) return;
      pushToast({ title: "已踢出该设备会话", tone: "info" });
      await loadDetail();
      if (mountedRef.current) onChanged();
    } catch (err) {
      if (!mountedRef.current) return;
      pushToast({
        title: "踢出设备失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    } finally {
      if (mountedRef.current) setKickingSid(null);
    }
  };

  return (
    <>
      <Dialog.Root open={userId !== null} onOpenChange={(o) => !o && onClose()}>
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 z-50 bg-black/60 backdrop-blur-sm" />
          <Dialog.Content className="fixed inset-y-0 right-0 z-[60] flex w-[96vw] max-w-3xl flex-col border-l border-hairline bg-panel text-xs shadow-2xl outline-none">
            <div className="flex items-center justify-between border-b border-hairline px-5 py-3.5">
              <div>
                <Dialog.Title className="flex items-center gap-2 text-sm font-bold text-ink1">
                  <span>用户详情：{detail?.username || "加载中..."}</span>
                  {detail && (
                    <span
                      className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                        detail.status === "disabled" ? "bg-up/15 text-up" : "bg-down/15 text-down"
                      }`}
                    >
                      {labelOf(USER_STATUS_LABELS, detail.status)}
                    </span>
                  )}
                  {detail?.is_online && (
                    <span className="rounded bg-optic/15 px-1.5 py-0.5 text-[10px] font-semibold text-optic">在线</span>
                  )}
                </Dialog.Title>
                <div className="font-mono-num mt-0.5 text-[11px] text-ink2">
                  用户标识：{detail?.user_id || "--"} · 最近活跃：{fmtDateTime(detail?.last_active_at)}
                </div>
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={loading}
                  onClick={() => void loadDetail()}
                  className="rounded border border-hairline bg-subtle p-1.5 text-ink2 hover:text-ink1"
                  title="刷新详情"
                >
                  <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
                </button>
                <Dialog.Close asChild>
                  <button
                    type="button"
                    aria-label="关闭"
                    className="rounded p-1.5 text-ink2 hover:bg-subtle hover:text-ink1"
                  >
                    <X className="h-4 w-4" />
                  </button>
                </Dialog.Close>
              </div>
            </div>

            <div className="flex-1 space-y-5 overflow-y-auto p-5">
              {!detail ? (
                <div className="py-12 text-center text-ink2">正在读取用户完整档案...</div>
              ) : (
                <>
                  {/* Quick Governance Actions */}
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      disabled={isSelf && detail.status !== "disabled"}
                      onClick={() => setActionMode("status")}
                      title={isSelf ? "不可禁用当前登录管理员" : undefined}
                      className={`inline-flex items-center gap-1.5 rounded-md border px-3 py-1.5 font-semibold disabled:cursor-not-allowed disabled:opacity-45 ${
                        detail.status === "disabled"
                          ? "border-down/50 bg-down/15 text-down"
                          : "border-up/50 bg-up/15 text-up"
                      }`}
                    >
                      <ShieldBan className="h-3.5 w-3.5" />
                      {detail.status === "disabled" ? "解禁账号" : "软禁用账号"}
                    </button>
                    <button
                      type="button"
                      onClick={() => setActionMode("force_logout")}
                      className="inline-flex items-center gap-1.5 rounded-md border border-hairline bg-subtle px-3 py-1.5 font-semibold text-ink1 hover:border-up hover:text-up"
                    >
                      <LogOut className="h-3.5 w-3.5" />
                      全端强制下线
                    </button>
                    <button
                      type="button"
                      onClick={() => setActionMode("reset_pwd")}
                      className="inline-flex items-center gap-1.5 rounded-md border border-hairline bg-subtle px-3 py-1.5 font-semibold text-gold hover:border-gold"
                    >
                      <KeyRound className="h-3.5 w-3.5" />
                      重置临时密码
                    </button>
                    <button
                      type="button"
                      onClick={() => setActionMode("membership")}
                      className="inline-flex items-center gap-1.5 rounded-md border border-hairline bg-subtle px-3 py-1.5 font-semibold text-optic hover:border-optic"
                    >
                      <Crown className="h-3.5 w-3.5" />
                      调整会员
                    </button>
                    <button
                      type="button"
                      onClick={() => setActionMode("quota_overrides")}
                      className="inline-flex items-center gap-1.5 rounded-md border border-hairline bg-subtle px-3 py-1.5 font-semibold text-ink1 hover:border-optic"
                    >
                      <SlidersHorizontal className="h-3.5 w-3.5" />
                      临时配额 ({detail.quota_overrides?.length ?? 0})
                    </button>
                  </div>

                  {/* Profile & Role Form */}
                  <form onSubmit={(e) => void handleSaveProfile(e)} className="subtle-card space-y-3 p-3.5">
                    <div className="flex items-center justify-between">
                      <span className="font-bold text-ink1">基本资料与角色备注</span>
                      <button
                        type="submit"
                        disabled={savingPatch}
                        className="rounded bg-optic px-3 py-1 text-[11px] font-semibold text-[var(--control-ink)] disabled:opacity-50"
                      >
                        {savingPatch ? "保存中..." : "保存资料"}
                      </button>
                    </div>
                    <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                      <label className="space-y-1">
                        <span className="text-[11px] text-ink2">显示昵称</span>
                        <input
                          value={editDisplayName}
                          onChange={(e) => setEditDisplayName(e.target.value)}
                          className="w-full rounded border border-hairline bg-panel px-2.5 py-1.5 text-ink1"
                        />
                      </label>
                      <label className="space-y-1">
                        <span className="text-[11px] text-ink2">
                          系统角色 {isSelf ? "（当前登录本人不可降级）" : ""}
                        </span>
                        <PrecisionSelect<typeof editRole>
                          variant="field"
                          disabled={isSelf}
                          value={editRole}
                          onChange={setEditRole}
                          options={[["trader", "交易员"], ["admin", "管理员"]]}
                        />
                      </label>
                      <label className="space-y-1">
                        <span className="text-[11px] text-ink2">邮箱</span>
                        <input
                          value={editEmail}
                          onChange={(e) => setEditEmail(e.target.value)}
                          className="w-full rounded border border-hairline bg-panel px-2.5 py-1.5 text-ink1"
                        />
                      </label>
                      <label className="space-y-1">
                        <span className="text-[11px] text-ink2">手机号</span>
                        <input
                          value={editPhone}
                          onChange={(e) => setEditPhone(e.target.value)}
                          className="font-mono-num w-full rounded border border-hairline bg-panel px-2.5 py-1.5 text-ink1"
                        />
                      </label>
                    </div>
                    <label className="flex items-start gap-2 rounded-xl bg-subtle px-3 py-2 text-[12px] text-ink1">
                      <input
                        type="checkbox"
                        className="mt-0.5"
                        checked={isTest}
                        onChange={(e) => setIsTest(e.target.checked)}
                      />
                      <span>
                        测试账号
                        <span className="mt-1 block text-[11px] text-ink2">
                          从各周研究流程和留存统计中排除，仍记录实际用量。
                        </span>
                      </span>
                    </label>
                    <label className="block space-y-1">
                      <span className="text-[11px] text-ink2">管理员备注</span>
                      <input
                        value={editNote}
                        onChange={(e) => setEditNote(e.target.value)}
                        className="w-full rounded border border-hairline bg-panel px-2.5 py-1.5 text-ink1"
                      />
                    </label>
                  </form>

                  {/* Membership & Quota Snapshot */}
                  <section className="subtle-card space-y-2 p-3.5">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-bold text-ink1">
                        当前套餐：{labelOf(PLAN_LABELS, detail.membership?.plan_code)}
                      </span>
                      <span className="font-mono-num text-[11px] text-ink2">
                        到期：{detail.membership?.expires_at ? fmtDateTime(detail.membership.expires_at) : "长期有效"}
                      </span>
                    </div>
                    <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
                      {Object.entries(detail.membership?.quotas ?? {}).map(([key, val]) => (
                        <div key={key} className="rounded border border-hairline bg-panel px-2.5 py-1.5">
                          <div className="text-[10px] text-ink2">{QUOTA_KEY_LABELS[key] || key}</div>
                          <div className="font-mono-num text-xs font-bold text-ink1">{fmtSafeInt(val)}</div>
                        </div>
                      ))}
                    </div>
                  </section>

                  {/* Active Device Sessions */}
                  <section className="space-y-2">
                    <div className="flex items-center gap-1.5 font-bold text-ink1">
                      <MonitorSmartphone className="h-4 w-4 text-optic" />
                      <span>活跃登录设备 ({detail.sessions.length})</span>
                    </div>
                    <div className="overflow-x-auto rounded-lg border border-hairline">
                      <table className="w-full border-collapse text-[11px]">
                        <thead className="border-b border-hairline bg-rail text-left text-ink2">
                          <tr>
                            <th className="px-2.5 py-2">设备</th>
                            <th className="px-2.5 py-2">来源地址</th>
                            <th className="px-2.5 py-2">最近活跃</th>
                            <th className="px-2.5 py-2 text-right">操作</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-hairline/60">
                          {detail.sessions.length === 0 ? (
                            <tr>
                              <td colSpan={4} className="py-4 text-center text-ink2">
                                暂无活跃设备会话
                              </td>
                            </tr>
                          ) : (
                            detail.sessions.map((s) => (
                              <tr key={s.session_id}>
                                <td className="px-2.5 py-2 text-ink1">{s.device_label || "未知设备"}</td>
                                <td className="font-mono-num px-2.5 py-2 text-ink2">{s.ip_address || "--"}</td>
                                <td className="font-mono-num px-2.5 py-2 text-ink2">{fmtDateTime(s.last_seen_at)}</td>
                                <td className="px-2.5 py-2 text-right">
                                  <button
                                    type="button"
                                    disabled={kickingSid === s.session_id}
                                    onClick={() => void handleKickSession(s.session_id)}
                                    className="rounded border border-up/40 bg-up/10 px-2 py-0.5 text-[10px] font-semibold text-up hover:bg-up/20 disabled:opacity-50"
                                  >
                                    {kickingSid === s.session_id ? "踢出中..." : "踢下线"}
                                  </button>
                                </td>
                              </tr>
                            ))
                          )}
                        </tbody>
                      </table>
                    </div>
                  </section>

                  {/* Recent 30 Login Events */}
                  <section className="space-y-2">
                    <div className="font-bold text-ink1">近 30 条登录流水 ({detail.login_events.length})</div>
                    <div className="max-h-52 overflow-auto rounded-lg border border-hairline">
                      <table className="w-full border-collapse text-[11px]">
                        <thead className="sticky top-0 border-b border-hairline bg-rail text-left text-ink2">
                          <tr>
                            <th className="px-2.5 py-1.5">结果</th>
                            <th className="px-2.5 py-1.5">失败原因</th>
                            <th className="px-2.5 py-1.5">设备</th>
                            <th className="px-2.5 py-1.5">来源地址</th>
                            <th className="px-2.5 py-1.5">时间</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-hairline/60">
                          {detail.login_events.length === 0 ? (
                            <tr>
                              <td colSpan={5} className="py-4 text-center text-ink2">
                                暂无登录流水
                              </td>
                            </tr>
                          ) : (
                            detail.login_events.map((ev) => (
                              <tr key={ev.event_id}>
                                <td
                                  className={`px-2.5 py-1.5 font-semibold ${ev.outcome === "SUCCESS" ? "text-down" : "text-up"}`}
                                >
                                  {labelOf(OUTCOME_LABELS, ev.outcome)}
                                </td>
                                <td className="px-2.5 py-1.5 text-ink2">{ev.failure_reason || "--"}</td>
                                <td className="px-2.5 py-1.5 text-ink1">{ev.device_label || "--"}</td>
                                <td className="font-mono-num px-2.5 py-1.5 text-ink2">{ev.ip_address || "--"}</td>
                                <td className="font-mono-num px-2.5 py-1.5 text-ink2">{fmtDateTime(ev.created_at)}</td>
                              </tr>
                            ))
                          )}
                        </tbody>
                      </table>
                    </div>
                  </section>

                  {/* Recent Audit Logs & Ledger */}
                  <section className="space-y-2">
                    <div className="font-bold text-ink1">近期审计与会员变动 ({detail.recent_audit_logs.length})</div>
                    <div className="max-h-48 overflow-auto rounded-lg border border-hairline">
                      <table className="w-full border-collapse text-[11px]">
                        <thead className="sticky top-0 border-b border-hairline bg-rail text-left text-ink2">
                          <tr>
                            <th className="px-2.5 py-1.5">分类</th>
                            <th className="px-2.5 py-1.5">动作</th>
                            <th className="px-2.5 py-1.5">结果</th>
                            <th className="px-2.5 py-1.5">时间</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-hairline/60">
                          {detail.recent_audit_logs.length === 0 ? (
                            <tr>
                              <td colSpan={4} className="py-4 text-center text-ink2">
                                暂无近期记录
                              </td>
                            </tr>
                          ) : (
                            detail.recent_audit_logs.map((log) => (
                              <tr key={log.log_id}>
                                <td className="px-2.5 py-1.5 text-ink2">{labelOf(CATEGORY_LABELS, log.category)}</td>
                                <td className="font-mono-num px-2.5 py-1.5 text-ink1">{log.action}</td>
                                <td className="px-2.5 py-1.5 text-ink2">{labelOf(OUTCOME_LABELS, log.outcome)}</td>
                                <td className="font-mono-num px-2.5 py-1.5 text-ink2">{fmtDateTime(log.created_at)}</td>
                              </tr>
                            ))
                          )}
                        </tbody>
                      </table>
                    </div>
                  </section>
                </>
              )}
            </div>
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>

      <UserDetailActionModals
        mode={actionMode}
        detail={detail}
        onClose={() => setActionMode(null)}
        onUpdated={async () => {
          await loadDetail();
          onChanged();
        }}
      />
    </>
  );
}
