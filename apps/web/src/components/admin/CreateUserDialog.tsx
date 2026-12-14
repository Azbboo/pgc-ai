"use client";

import { useState } from "react";
import * as Dialog from "@/components/shared/ControlledDialog";
import { UserPlus, X } from "lucide-react";
import type { ApiAdminUserSummary } from "@pgc-ai/api-contract";
import { adminApi } from "@/lib/adminApi";
import { useTerminalStore } from "@/stores/useTerminalStore";

interface CreateUserDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onCreated: (user: ApiAdminUserSummary) => void;
}

export function CreateUserDialog({ open, onOpenChange, onCreated }: CreateUserDialogProps) {
  const pushToast = useTerminalStore((s) => s.pushToast);

  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [role, setRole] = useState<"trader" | "admin">("trader");
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [planCode, setPlanCode] = useState("free");
  const [durationDays, setDurationDays] = useState("30");
  const [mustChangePassword, setMustChangePassword] = useState(true);
  const [adminNote, setAdminNote] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const resetForm = () => {
    setUsername("");
    setPassword("");
    setDisplayName("");
    setRole("trader");
    setEmail("");
    setPhone("");
    setPlanCode("free");
    setDurationDays("30");
    setMustChangePassword(true);
    setAdminNote("");
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const cleanUser = username.trim();
    if (cleanUser.length < 3 || cleanUser.length > 32) {
      pushToast({ title: "用户名长度需在 3~32 位之间", tone: "warn" });
      return;
    }
    if (password.length < 6 || password.length > 128) {
      pushToast({ title: "初始密码长度需在 6~128 位之间", tone: "warn" });
      return;
    }
    const parsedDays = Number(durationDays);
    if (planCode !== "free" && (!Number.isInteger(parsedDays) || parsedDays < 1 || parsedDays > 36500)) {
      pushToast({ title: "会员天数需为 1~36500 之间的整数", tone: "warn" });
      return;
    }

    setSubmitting(true);
    try {
      const created = await adminApi.createUser({
        username: cleanUser,
        password,
        display_name: displayName.trim() || undefined,
        role,
        email: email.trim() || undefined,
        phone: phone.trim() || undefined,
        plan_code: planCode,
        duration_days: planCode === "free" ? undefined : parsedDays,
        must_change_password: mustChangePassword,
        admin_note: adminNote.trim() || undefined,
      });
      pushToast({ title: `已创建用户 ${created.username}`, tone: "success" });
      resetForm();
      onOpenChange(false);
      onCreated(created);
    } catch (err) {
      pushToast({
        title: "手动开户失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-black/65 backdrop-blur-sm" />
        <Dialog.Content className="fixed left-1/2 top-1/2 z-[60] max-h-[90vh] w-[94vw] max-w-lg -translate-x-1/2 -translate-y-1/2 overflow-y-auto rounded-xl border border-hairline bg-panel p-5 text-xs shadow-2xl outline-none">
          <div className="flex items-center justify-between border-b border-hairline pb-3">
            <Dialog.Title className="flex items-center gap-2 text-sm font-bold text-ink1">
              <UserPlus className="h-4 w-4 text-optic" />
              手动开户
            </Dialog.Title>
            <Dialog.Close asChild>
              <button type="button" aria-label="关闭" className="rounded p-1 text-ink2 hover:bg-subtle hover:text-ink1">
                <X className="h-4 w-4" />
              </button>
            </Dialog.Close>
          </div>

          <form onSubmit={(e) => void handleSubmit(e)} className="mt-4 space-y-3">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <label className="space-y-1">
                <span className="block text-[11px] font-medium text-ink2">用户名（3~32位）*</span>
                <input
                  required
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  placeholder="例如：trader_vip01"
                  className="font-mono-num w-full rounded-md border border-hairline bg-subtle px-2.5 py-1.5 text-ink1 outline-none focus:border-optic"
                />
              </label>
              <label className="space-y-1">
                <span className="block text-[11px] font-medium text-ink2">初始密码（至少6位）*</span>
                <input
                  required
                  type="password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="设置初始登录密码"
                  className="font-mono-num w-full rounded-md border border-hairline bg-subtle px-2.5 py-1.5 text-ink1 outline-none focus:border-optic"
                />
              </label>
              <label className="space-y-1">
                <span className="block text-[11px] font-medium text-ink2">显示昵称</span>
                <input
                  value={displayName}
                  onChange={(e) => setDisplayName(e.target.value)}
                  placeholder="留空则同用户名"
                  className="w-full rounded-md border border-hairline bg-subtle px-2.5 py-1.5 text-ink1 outline-none focus:border-optic"
                />
              </label>
              <label className="space-y-1">
                <span className="block text-[11px] font-medium text-ink2">账号角色</span>
                <select
                  value={role}
                  onChange={(e) => setRole(e.target.value === "admin" ? "admin" : "trader")}
                  className="w-full rounded-md border border-hairline bg-subtle px-2.5 py-1.5 text-ink1 outline-none focus:border-optic"
                >
                  <option value="trader">交易员</option>
                  <option value="admin">系统管理员</option>
                </select>
              </label>
              <label className="space-y-1">
                <span className="block text-[11px] font-medium text-ink2">邮箱（选填）</span>
                <input
                  type="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="user@example.com"
                  className="w-full rounded-md border border-hairline bg-subtle px-2.5 py-1.5 text-ink1 outline-none focus:border-optic"
                />
              </label>
              <label className="space-y-1">
                <span className="block text-[11px] font-medium text-ink2">手机号（选填）</span>
                <input
                  value={phone}
                  onChange={(e) => setPhone(e.target.value)}
                  placeholder="13800138000"
                  className="font-mono-num w-full rounded-md border border-hairline bg-subtle px-2.5 py-1.5 text-ink1 outline-none focus:border-optic"
                />
              </label>
              <label className="space-y-1">
                <span className="block text-[11px] font-medium text-ink2">初始会员档位</span>
                <select
                  value={planCode}
                  onChange={(e) => setPlanCode(e.target.value)}
                  className="w-full rounded-md border border-hairline bg-subtle px-2.5 py-1.5 text-ink1 outline-none focus:border-optic"
                >
                  <option value="free">免费版</option>
                  <option value="pro">专业版</option>
                  <option value="vip">旗舰版</option>
                </select>
              </label>
              {planCode !== "free" && (
                <label className="space-y-1">
                  <span className="block text-[11px] font-medium text-ink2">开通时长（天）</span>
                  <input
                    type="number"
                    min={1}
                    max={36500}
                    value={durationDays}
                    onChange={(e) => setDurationDays(e.target.value)}
                    className="font-mono-num w-full rounded-md border border-hairline bg-subtle px-2.5 py-1.5 text-ink1 outline-none focus:border-optic"
                  />
                </label>
              )}
            </div>

            <label className="flex items-center gap-2 text-xs text-ink1">
              <input
                type="checkbox"
                checked={mustChangePassword}
                onChange={(e) => setMustChangePassword(e.target.checked)}
                className="rounded border-hairline"
              />
              <span>首次登录强制要求修改密码</span>
            </label>

            <label className="block space-y-1">
              <span className="block text-[11px] font-medium text-ink2">管理员备注</span>
              <input
                value={adminNote}
                onChange={(e) => setAdminNote(e.target.value)}
                placeholder="开户来源或内测备注"
                className="w-full rounded-md border border-hairline bg-subtle px-2.5 py-1.5 text-ink1 outline-none focus:border-optic"
              />
            </label>

            <div className="flex justify-end gap-2 border-t border-hairline pt-3">
              <button
                type="button"
                onClick={() => onOpenChange(false)}
                className="rounded-md border border-hairline bg-subtle px-3 py-1.5 text-ink2 hover:text-ink1"
              >
                取消
              </button>
              <button
                type="submit"
                disabled={submitting}
                className="rounded-md bg-optic px-4 py-1.5 font-semibold text-[var(--control-ink)] hover:opacity-90 disabled:opacity-50"
              >
                {submitting ? "创建中..." : "确认开户"}
              </button>
            </div>
          </form>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
