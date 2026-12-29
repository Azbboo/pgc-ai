"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import * as Dialog from "@/components/shared/ControlledDialog";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { ApiAccountSessionItem } from "@pgc-ai/api-contract";
import {
  AlertTriangle,
  CheckCircle2,
  KeyRound,
  Laptop,
  Loader2,
  LogOut,
  ShieldAlert,
  UserCog,
} from "lucide-react";
import { accountApi } from "@/lib/accountApi";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";

function fmtTime(raw: string | null | undefined): string {
  if (!raw) return "--";
  const d = new Date(raw);
  if (Number.isNaN(d.getTime())) return String(raw).slice(0, 16);
  return d.toLocaleString("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

// A retry may rotate the token while keeping the same signed-in account.
export async function changeSessionPassword(token: string, oldPassword: string, newPassword: string) {
  const owner = useAuthStore.getState();
  if (!owner.authUser || owner.accessToken !== token) return false;
  if (newPassword.trim() === oldPassword.trim()) {
    useTerminalStore.getState().pushToast({ title: "新密码不能与当前密码相同", tone: "danger" });
    return false;
  }
  const result = await accountApi.changePassword(token, {
    old_password: oldPassword,
    new_password: newPassword,
  });
  const current = useAuthStore.getState();
  if (current.generation !== owner.generation || current.authUser?.user_id !== owner.authUser.user_id) return false;
  current.setAuth({ ...current.authUser, must_change_password: false }, result.access_token);
  return true;
}

export function SecurityDevicesTab({ required = false }: { required?: boolean }) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const accessToken = useAuthStore((s) => s.accessToken);
  const authUser = useAuthStore((s) => s.authUser);
  const setAuth = useAuthStore((s) => s.setAuth);
  const pushToast = useTerminalStore((s) => s.pushToast);

  const uid = authUser?.user_id ?? "guest";

  const profileQuery = useQuery({
    queryKey: ["account", "profile", uid],
    queryFn: () => accountApi.getProfile(accessToken),
    enabled: Boolean(accessToken) && !required,
  });

  const sessionsQuery = useQuery({
    queryKey: ["account", "sessions", uid],
    queryFn: () => accountApi.listSessions(accessToken),
    enabled: Boolean(accessToken) && !required,
  });

  const [displayName, setDisplayName] = useState("");
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [profileBusy, setProfileBusy] = useState(false);

  const [oldPassword, setOldPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [pwdBusy, setPwdBusy] = useState(false);
  const [pwdError, setPwdError] = useState<string | null>(null);

  const [kickTarget, setKickTarget] = useState<ApiAccountSessionItem | null>(null);
  const [kickBusy, setKickBusy] = useState(false);
  const kickTargetIdRef = useRef<string | null>(null);
  kickTargetIdRef.current = kickTarget?.session_id ?? null;

  useEffect(() => {
    const p = profileQuery.data;
    if (p) {
      setDisplayName(p.display_name || "");
      setEmail(p.email || "");
      setPhone(p.phone || "");
    }
  }, [profileQuery.data]);

  const mustChangePwd = Boolean(
    authUser?.must_change_password || profileQuery.data?.must_change_password
  );

  const handleSaveProfile = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!accessToken) return;
    setProfileBusy(true);
    try {
      const updated = await accountApi.updateProfile(accessToken, {
        display_name: displayName.trim() || undefined,
        email: email.trim() || null,
        phone: phone.trim() || null,
      });
      if (authUser) {
        setAuth(
          {
            ...authUser,
            display_name: updated.display_name,
            email: updated.email,
            phone: updated.phone,
          },
          accessToken
        );
      }
      await queryClient.invalidateQueries({ queryKey: ["account", "profile"] });
      pushToast({ title: "个人资料已更新", tone: "success" });
    } catch (err) {
      pushToast({
        title: "资料保存失败",
        description: err instanceof Error ? err.message : "请检查填写格式",
        tone: "danger",
      });
    } finally {
      setProfileBusy(false);
    }
  };

  const handleChangePassword = async (e: React.FormEvent) => {
    e.preventDefault();
    setPwdError(null);
    if (!oldPassword) {
      setPwdError("请输入当前登录密码");
      return;
    }
    if (newPassword.length < 6) {
      setPwdError("新密码长度至少需要 6 位");
      return;
    }
    if (!accessToken) return;
    setPwdBusy(true);
    try {
      if (!(await changeSessionPassword(accessToken, oldPassword, newPassword))) return;
      setOldPassword("");
      setNewPassword("");
      router.replace(required ? "/" : "/account?tab=security", { scroll: false });
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["account", "profile"] }),
        queryClient.invalidateQueries({ queryKey: ["account", "sessions"] }),
      ]);
      pushToast({
        title: "登录密码修改成功",
        description: "其他旧设备登录会话已自动失效",
        tone: "success",
      });
    } catch (err) {
      setPwdError(err instanceof Error ? err.message : "修改密码失败，请核对当前密码");
    } finally {
      setPwdBusy(false);
    }
  };

  const handleConfirmKick = async () => {
    if (!accessToken || !kickTarget) return;
    const targetId = kickTarget.session_id;
    setKickBusy(true);
    try {
      await accountApi.kickSession(accessToken, targetId);
      if (kickTargetIdRef.current === targetId) setKickTarget(null);
      await queryClient.invalidateQueries({ queryKey: ["account", "sessions"] });
      pushToast({ title: "已下线该登录设备", tone: "success" });
    } catch (err) {
      pushToast({
        title: "下线失败",
        description: err instanceof Error ? err.message : "请稍后重试",
        tone: "danger",
      });
    } finally {
      setKickBusy(false);
    }
  };

  const passwordForm = (
    <section className="panel-card p-4">
      <div className="mb-3 flex items-center gap-2">
        <KeyRound className="h-4 w-4 text-gold" />
        <h3 className="text-sm font-bold text-ink1">修改登录密码</h3>
      </div>
      <form onSubmit={handleChangePassword} className="space-y-3 text-xs">
        <div>
          <label htmlFor="current-password" className="mb-1 block text-ink1">当前密码</label>
          <input
            type="password"
            id="current-password"
            autoComplete="current-password"
            value={oldPassword}
            onChange={(e) => {
              setOldPassword(e.target.value);
              if (pwdError) setPwdError(null);
            }}
            placeholder="请输入当前密码"
            className="h-9 w-full rounded-subtle border border-hairline bg-subtle px-3 text-ink1 outline-none placeholder:text-ink2 focus:border-optic"
          />
        </div>
        <div>
          <label htmlFor="new-password" className="mb-1 block text-ink1">新密码（至少 6 位）</label>
          <input
            type="password"
            id="new-password"
            autoComplete="new-password"
            value={newPassword}
            onChange={(e) => {
              setNewPassword(e.target.value);
              if (pwdError) setPwdError(null);
            }}
            placeholder="请输入新密码"
            className="h-9 w-full rounded-subtle border border-hairline bg-subtle px-3 text-ink1 outline-none placeholder:text-ink2 focus:border-optic"
          />
        </div>
        {pwdError && (
          <div className="flex items-center gap-1.5 rounded-subtle border border-up/40 bg-up/10 px-2.5 py-1.5 text-up">
            <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
            <span>{pwdError}</span>
          </div>
        )}
        <p className="text-[11px] text-ink2">
          修改密码后将自动保留当前浏览器会话，并令其余已登录设备立即下线。
        </p>
        <button
          type="submit"
          disabled={pwdBusy}
          className="inline-flex h-9 items-center gap-1.5 rounded-subtle border border-gold/60 bg-gold/15 px-4 font-bold text-gold hover:bg-gold hover:text-[var(--gold-ink)] disabled:opacity-50"
        >
          {pwdBusy && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
          更新密码
        </button>
      </form>
    </section>
  );
  if (required) return passwordForm;

  const sessions = sessionsQuery.data?.items ?? sessionsQuery.data?.sessions ?? [];

  return (
    <div className="space-y-4">
      {mustChangePwd && (
        <div
          role="alert"
          className="flex items-start gap-2.5 rounded-subtle border border-up/50 bg-up/10 px-4 py-3 text-xs text-up"
        >
          <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" />
          <div>
            <div className="font-bold">请立即修改初始/临时登录密码</div>
            <div className="mt-0.5 text-ink1">
              当前账户使用的是管理员重置的一次性临时密码，请在下方设置您的专属新密码以确保账户安全。
            </div>
          </div>
        </div>
      )}

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {/* Profile Form */}
        <section className="panel-card p-4">
          <div className="mb-3 flex items-center gap-2">
            <UserCog className="h-4 w-4 text-optic" />
            <h3 className="text-sm font-bold text-ink1">基本资料</h3>
          </div>
          <form onSubmit={handleSaveProfile} className="space-y-3 text-xs">
            <div>
              <label className="mb-1 block text-ink2">用户名（不可变更）</label>
              <input
                disabled
                value={profileQuery.data?.username ?? authUser?.username ?? ""}
                className="font-mono-num h-9 w-full rounded-subtle border border-hairline bg-subtle/60 px-3 text-ink2"
              />
            </div>
            <div>
              <label className="mb-1 block text-ink1">交易昵称</label>
              <input
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                maxLength={32}
                placeholder="请输入交易昵称"
                className="h-9 w-full rounded-subtle border border-hairline bg-subtle px-3 text-ink1 outline-none placeholder:text-ink2 focus:border-optic"
              />
            </div>
            <div>
              <label className="mb-1 block text-ink1">绑定邮箱（选填）</label>
              <input
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="name@example.com"
                className="font-mono-num h-9 w-full rounded-subtle border border-hairline bg-subtle px-3 text-ink1 outline-none focus:border-optic"
              />
            </div>
            <div>
              <label className="mb-1 block text-ink1">联系手机号（选填）</label>
              <input
                value={phone}
                onChange={(e) => setPhone(e.target.value)}
                placeholder="请输入手机号"
                className="font-mono-num h-9 w-full rounded-subtle border border-hairline bg-subtle px-3 text-ink1 outline-none focus:border-optic"
              />
            </div>
            <button
              type="submit"
              disabled={profileBusy}
              className="inline-flex h-9 items-center gap-1.5 rounded-subtle bg-optic px-4 font-bold text-[var(--control-ink)] hover:opacity-90 disabled:opacity-50"
            >
              {profileBusy && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              保存资料
            </button>
          </form>
        </section>

        {passwordForm}
      </div>

      {/* Active Login Devices */}
      <section className="panel-card p-4">
        <div className="mb-3 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Laptop className="h-4 w-4 text-optic" />
            <h3 className="text-sm font-bold text-ink1">活跃登录设备与会话</h3>
          </div>
          <span className="font-mono-num text-[11px] text-ink2">共 {sessions.length} 个有效会话</span>
        </div>

        {sessionsQuery.isLoading ? (
          <div className="flex items-center justify-center gap-2 py-8 text-xs text-ink2">
            <Loader2 className="h-4 w-4 animate-spin text-optic" />
            正在读取设备会话...
          </div>
        ) : sessions.length === 0 ? (
          <div className="py-6 text-center text-xs text-ink2">暂无其他活跃设备记录</div>
        ) : (
          <div className="space-y-2">
            {sessions.map((s) => (
              <div
                key={s.session_id}
                className="flex flex-wrap items-center justify-between gap-3 rounded-subtle border border-hairline bg-subtle/60 px-3 py-2.5 text-xs"
              >
                <div className="min-w-0 space-y-0.5">
                  <div className="flex items-center gap-2">
                    <span className="font-semibold text-ink1">{s.device_label || "未知设备"}</span>
                    {s.is_current && (
                      <span className="inline-flex items-center gap-1 rounded-subtle bg-down/15 px-1.5 py-0.5 text-[10px] font-bold text-down">
                        <CheckCircle2 className="h-3 w-3" />
                        当前设备
                      </span>
                    )}
                  </div>
                  <div className="font-mono-num flex flex-wrap items-center gap-3 text-[11px] text-ink2">
                    <span>登录地址：{s.ip_address || "--"}</span>
                    <span>最近活跃：{fmtTime(s.last_seen_at || s.created_at)}</span>
                    <span>到期：{fmtTime(s.expires_at)}</span>
                  </div>
                </div>

                {!s.is_current && (
                  <button
                    type="button"
                    onClick={() => setKickTarget(s)}
                    className="inline-flex items-center gap-1 rounded-subtle border border-up/40 bg-up/10 px-2.5 py-1 text-[11px] font-semibold text-up hover:bg-up hover:text-white"
                  >
                    <LogOut className="h-3 w-3" />
                    下线此设备
                  </button>
                )}
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Radix Confirmation Dialog for Single-Device Kick */}
      <Dialog.Root open={Boolean(kickTarget)} onOpenChange={(o) => !o && setKickTarget(null)}>
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 z-40 bg-black/65 backdrop-blur-sm" />
          <Dialog.Content className="fixed left-1/2 top-1/3 z-50 w-[90vw] max-w-md -translate-x-1/2 rounded-card border border-hairline bg-panel p-5 shadow-2xl outline-none">
            <Dialog.Title className="text-sm font-bold text-ink1">确认下线该设备？</Dialog.Title>
            <Dialog.Description className="mt-2 text-xs leading-relaxed text-ink2">
              {kickTarget
                ? `设备「${kickTarget.device_label || "未知设备"}」（${kickTarget.ip_address || "--"}）上的登录状态将立即失效，若对方正在看盘也会同步断开。`
                : "正在关闭确认窗口…"}
            </Dialog.Description>
            <div className="mt-4 flex justify-end gap-2 text-xs">
              <Dialog.Close className="rounded-subtle border border-hairline bg-subtle px-3 py-1.5 text-ink1 hover:border-optic">
                取消
              </Dialog.Close>
              <button
                type="button"
                disabled={kickBusy || !kickTarget}
                onClick={() => void handleConfirmKick()}
                className="inline-flex items-center gap-1 rounded-subtle bg-up px-3.5 py-1.5 font-bold text-white hover:opacity-90 disabled:opacity-50"
              >
                {kickBusy && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                确认下线
              </button>
            </div>
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
    </div>
  );
}
