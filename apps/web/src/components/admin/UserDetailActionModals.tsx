"use client";

import { useEffect, useState } from "react";
import * as Dialog from "@/components/shared/ControlledDialog";
import { Check, Copy, KeyRound, ShieldAlert, X } from "lucide-react";
import type { AdminUserDetailTyped } from "@/components/admin/adminTypes";
import { UserQuotaOverridesDialog } from "@/components/admin/UserQuotaOverridesDialog";
import { adminApi } from "@/lib/adminApi";
import { copyTextSafe } from "@/lib/formatters";
import { useTerminalStore } from "@/stores/useTerminalStore";

export type UserActionModalMode =
  | null
  | "status"
  | "force_logout"
  | "reset_pwd"
  | "membership"
  | "quota_overrides";

interface UserDetailActionModalsProps {
  mode: UserActionModalMode;
  detail: AdminUserDetailTyped | null;
  onClose: () => void;
  onUpdated: () => Promise<void>;
}

export function UserDetailActionModals({ mode, detail, onClose, onUpdated }: UserDetailActionModalsProps) {
  const pushToast = useTerminalStore((s) => s.pushToast);

  const [busy, setBusy] = useState(false);
  const [reason, setReason] = useState("");
  const [customPassword, setCustomPassword] = useState("");
  const [generatedPassword, setGeneratedPassword] = useState<string | null>(null);
  const [copiedPwd, setCopiedPwd] = useState(false);

  const [grantPlan, setGrantPlan] = useState("pro");
  const [grantAction, setGrantAction] = useState<"grant" | "extend" | "upgrade" | "downgrade" | "revoke">(
    "grant"
  );
  const [grantDays, setGrantDays] = useState("30");
  const [grantNote, setGrantNote] = useState("");

  useEffect(() => {
    if (!detail || !mode) return;
    setReason("");
    setCustomPassword("");
    setGeneratedPassword(null);
    setCopiedPwd(false);
    setGrantPlan(detail.membership?.plan_code === "vip" ? "vip" : "pro");
    setGrantAction("grant");
    setGrantDays("30");
    setGrantNote("");
  }, [detail, mode]);

  if (!detail || !mode) return null;

  if (mode === "quota_overrides") {
    return <UserQuotaOverridesDialog open detail={detail} onClose={onClose} onUpdated={onUpdated} />;
  }

  const isDisabled = detail.status === "disabled";

  const handleConfirmStatus = async () => {
    setBusy(true);
    try {
      await adminApi.setUserStatus(detail.user_id, {
        status: isDisabled ? "active" : "disabled",
        reason: reason.trim(),
      });
      pushToast({
        title: isDisabled ? `已解禁用户 ${detail.username}` : `已软禁用用户 ${detail.username}`,
        tone: isDisabled ? "success" : "warn",
      });
      await onUpdated();
      onClose();
    } catch (err) {
      pushToast({
        title: "状态变更失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    } finally {
      setBusy(false);
    }
  };

  const handleConfirmForceLogout = async () => {
    setBusy(true);
    try {
      const res = await adminApi.forceLogout(detail.user_id, {
        reason: reason.trim() || undefined,
      });
      pushToast({
        title: `已强制下线 ${detail.username}`,
        description: `共吊销 ${res.revoked_sessions ?? 0} 个活跃会话`,
        tone: "info",
      });
      await onUpdated();
      onClose();
    } catch (err) {
      pushToast({
        title: "强制下线失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    } finally {
      setBusy(false);
    }
  };

  const handleConfirmResetPwd = async () => {
    const trimmed = customPassword.trim();
    if (trimmed && (trimmed.length < 6 || trimmed.length > 128)) {
      pushToast({ title: "自定义密码长度需在 6~128 位之间", tone: "warn" });
      return;
    }
    setBusy(true);
    try {
      const res = await adminApi.resetPassword(detail.user_id, trimmed ? { new_password: trimmed } : {});
      if (res.generated_password) {
        setGeneratedPassword(res.generated_password);
      } else {
        pushToast({ title: "已重置密码并吊销全部会话", tone: "success" });
        onClose();
      }
      await onUpdated();
    } catch (err) {
      pushToast({
        title: "重置密码失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    } finally {
      setBusy(false);
    }
  };

  const handleConfirmMembership = async () => {
    const daysNum = Number(grantDays);
    if (
      grantAction !== "revoke" &&
      grantPlan !== "free" &&
      (!Number.isInteger(daysNum) || daysNum < 1 || daysNum > 36500)
    ) {
      pushToast({ title: "时长需为 1~36500 天的整数", tone: "warn" });
      return;
    }
    setBusy(true);
    try {
      await adminApi.grantMembership(detail.user_id, {
        plan_code: grantAction === "revoke" ? "free" : grantPlan,
        duration_days: grantAction === "revoke" || grantPlan === "free" ? undefined : daysNum,
        action: grantAction,
        note: grantNote.trim(),
      });
      pushToast({ title: `已更新 ${detail.username} 会员权益`, tone: "success" });
      await onUpdated();
      onClose();
    } catch (err) {
      pushToast({
        title: "会员变更失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog.Root open onOpenChange={(o) => !o && onClose()}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-[70] bg-black/70 backdrop-blur-sm" />
        <Dialog.Content className="fixed left-1/2 top-1/2 z-[80] max-h-[88vh] w-[94vw] max-w-lg -translate-x-1/2 -translate-y-1/2 overflow-y-auto rounded-xl border border-hairline bg-panel p-5 text-xs shadow-2xl outline-none">
          <div className="flex items-center justify-between border-b border-hairline pb-3">
            <Dialog.Title className="flex items-center gap-2 text-sm font-bold text-ink1">
              {mode === "status" && (
                <>
                  <ShieldAlert className="h-4 w-4 text-up" />
                  {isDisabled ? "确认解禁账号" : "确认软禁用账号"}
                </>
              )}
              {mode === "force_logout" && "确认全端强制下线"}
              {mode === "reset_pwd" && (
                <>
                  <KeyRound className="h-4 w-4 text-gold" />
                  重置一次性临时密码
                </>
              )}
              {mode === "membership" && "调整会员档位与有效期"}
            </Dialog.Title>
            <Dialog.Close asChild>
              <button
                type="button"
                aria-label="关闭"
                className="rounded p-1 text-ink2 hover:bg-subtle hover:text-ink1"
              >
                <X className="h-4 w-4" />
              </button>
            </Dialog.Close>
          </div>

          {mode === "status" && (
            <div className="mt-4 space-y-3">
              <p className="text-ink2">
                目标账号：<b className="font-mono-num text-ink1">{detail.username}</b>。
                {isDisabled ? "解禁后该用户可恢复登录。" : "禁用后将立即吊销全部端会话并阻止登录。"}
              </p>
              <label className="block space-y-1">
                <span className="text-[11px] text-ink2">操作原因（写入审计记录）</span>
                <input
                  value={reason}
                  onChange={(e) => setReason(e.target.value)}
                  placeholder={isDisabled ? "例如：核实后恢复使用" : "例如：异常高频滥用"}
                  className="w-full rounded-md border border-hairline bg-subtle px-2.5 py-1.5 text-ink1 outline-none focus:border-optic"
                />
              </label>
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={onClose}
                  className="rounded-md border border-hairline bg-subtle px-3 py-1.5 text-ink2"
                >
                  取消
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void handleConfirmStatus()}
                  className={`rounded-md px-4 py-1.5 font-semibold text-white ${isDisabled ? "bg-down" : "bg-up"}`}
                >
                  {busy ? "处理中..." : isDisabled ? "确认解禁" : "确认禁用"}
                </button>
              </div>
            </div>
          )}

          {mode === "force_logout" && (
            <div className="mt-4 space-y-3">
              <p className="text-ink2">
                将递增 <b className="font-mono-num text-ink1">{detail.username}</b>{" "}
                的会话版本号并断开所有在线连接。
              </p>
              <label className="block space-y-1">
                <span className="text-[11px] text-ink2">下线通知文案</span>
                <input
                  value={reason}
                  onChange={(e) => setReason(e.target.value)}
                  placeholder="管理员强制下线，请重新登录"
                  className="w-full rounded-md border border-hairline bg-subtle px-2.5 py-1.5 text-ink1 outline-none focus:border-optic"
                />
              </label>
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={onClose}
                  className="rounded-md border border-hairline bg-subtle px-3 py-1.5 text-ink2"
                >
                  取消
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void handleConfirmForceLogout()}
                  className="rounded-md bg-up px-4 py-1.5 font-semibold text-white"
                >
                  {busy ? "执行中..." : "确认全端下线"}
                </button>
              </div>
            </div>
          )}

          {mode === "reset_pwd" && (
            <div className="mt-4 space-y-3">
              {generatedPassword ? (
                <div className="space-y-3">
                  <div className="rounded-lg border border-gold/40 bg-gold/10 p-3 text-ink1">
                    <div className="text-[11px] font-semibold text-gold">
                      一次性临时密码已生成（仅展示此一次）
                    </div>
                    <div className="mt-2 flex items-center justify-between gap-2 rounded border border-hairline bg-panel px-3 py-2">
                      <code className="font-mono-num text-sm font-bold text-ink1">{generatedPassword}</code>
                      <button
                        type="button"
                        onClick={() => {
                          void copyTextSafe(generatedPassword).then((ok) => {
                            if (ok) {
                              setCopiedPwd(true);
                              pushToast({ title: "临时密码已复制", tone: "success" });
                            }
                          });
                        }}
                        className="inline-flex items-center gap-1 rounded border border-optic/50 bg-optic/15 px-2 py-1 text-[11px] font-semibold text-optic"
                      >
                        {copiedPwd ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
                        {copiedPwd ? "已复制" : "复制"}
                      </button>
                    </div>
                    <p className="mt-2 text-[11px] text-ink2">
                      该账号全部在线会话已吊销，用户下次登录时必须修改密码。
                    </p>
                  </div>
                  <div className="flex justify-end">
                    <button
                      type="button"
                      onClick={onClose}
                      className="rounded-md bg-optic px-4 py-1.5 font-semibold text-[var(--control-ink)]"
                    >
                      完成
                    </button>
                  </div>
                </div>
              ) : (
                <>
                  <p className="text-ink2">
                    留空则由系统自动生成安全随机临时密码，重置后立即强制该用户下线。
                  </p>
                  <label className="block space-y-1">
                    <span className="text-[11px] text-ink2">自定义临时密码（选填，6~128位）</span>
                    <input
                      type="text"
                      value={customPassword}
                      onChange={(e) => setCustomPassword(e.target.value)}
                      placeholder="留空自动生成随机临时密码"
                      className="font-mono-num w-full rounded-md border border-hairline bg-subtle px-2.5 py-1.5 text-ink1 outline-none focus:border-optic"
                    />
                  </label>
                  <div className="flex justify-end gap-2 pt-2">
                    <button
                      type="button"
                      onClick={onClose}
                      className="rounded-md border border-hairline bg-subtle px-3 py-1.5 text-ink2"
                    >
                      取消
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void handleConfirmResetPwd()}
                      className="rounded-md bg-gold px-4 py-1.5 font-semibold text-[var(--gold-ink)]"
                    >
                      {busy ? "重置中..." : "确认重置密码"}
                    </button>
                  </div>
                </>
              )}
            </div>
          )}

          {mode === "membership" && (
            <div className="mt-4 space-y-3">
              <div className="grid grid-cols-2 gap-3">
                <label className="space-y-1">
                  <span className="text-[11px] text-ink2">变更动作</span>
                  <select
                    value={grantAction}
                    onChange={(e) => {
                      setGrantAction(e.target.value as typeof grantAction);
                      if (grantPlan === "free") setGrantPlan("pro");
                    }}
                    className="w-full rounded-md border border-hairline bg-subtle px-2.5 py-1.5 text-ink1"
                  >
                    <option value="grant">开通 / 授予</option>
                    <option value="extend">顺延到期时间</option>
                    <option value="upgrade">升级套餐</option>
                    <option value="downgrade">降级套餐</option>
                    <option value="revoke">撤销回落免费版</option>
                  </select>
                </label>
                <label className="space-y-1">
                  <span className="text-[11px] text-ink2">目标套餐</span>
                  <select
                    disabled={grantAction === "revoke"}
                    value={grantAction === "revoke" ? "free" : grantPlan}
                    onChange={(e) => setGrantPlan(e.target.value)}
                    className="w-full rounded-md border border-hairline bg-subtle px-2.5 py-1.5 text-ink1 disabled:opacity-50"
                  >
                    {(grantAction === "downgrade" || grantAction === "revoke") && (
                      <option value="free">免费版</option>
                    )}
                    <option value="pro">专业版</option>
                    <option value="vip">旗舰版</option>
                  </select>
                </label>
              </div>
              <p className="text-xs text-gold">
                {grantAction === "revoke" || grantAction === "downgrade"
                  ? "确认后立即替换当前套餐并清除原定接续安排，已有个人记录保留。"
                  : "同档按原到期日顺延，升级会保留原套餐剩余时间。"}
              </p>
              {grantAction !== "revoke" && grantPlan !== "free" && (
                <label className="block space-y-1">
                  <span className="text-[11px] text-ink2">变动天数（天）</span>
                  <input
                    type="number"
                    min={1}
                    max={36500}
                    value={grantDays}
                    onChange={(e) => setGrantDays(e.target.value)}
                    className="font-mono-num w-full rounded-md border border-hairline bg-subtle px-2.5 py-1.5 text-ink1"
                  />
                </label>
              )}
              <label className="block space-y-1">
                <span className="text-[11px] text-ink2">变动备注（记录至会员台账）</span>
                <input
                  value={grantNote}
                  onChange={(e) => setGrantNote(e.target.value)}
                  placeholder="例如：内测核心用户赠送"
                  className="w-full rounded-md border border-hairline bg-subtle px-2.5 py-1.5 text-ink1"
                />
              </label>
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={onClose}
                  className="rounded-md border border-hairline bg-subtle px-3 py-1.5 text-ink2"
                >
                  取消
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void handleConfirmMembership()}
                  className="rounded-md bg-optic px-4 py-1.5 font-semibold text-[var(--control-ink)]"
                >
                  {busy ? "提交中..." : "保存会员变更"}
                </button>
              </div>
            </div>
          )}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
