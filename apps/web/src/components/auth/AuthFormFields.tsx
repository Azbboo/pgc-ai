"use client";

import Link from "next/link";
import { useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Eye,
  EyeOff,
  KeyRound,
  Loader2,
  Lock,
  LogIn,
  User,
  UserPlus,
} from "lucide-react";
import type { PasswordStrength } from "./AuthHeroShowcase";

export interface AuthFormFieldsProps {
  mode: "login" | "register";
  registrationClosed: boolean;
  showInviteInput: boolean;
  busy: boolean;
  cooldownSec: number;
  username: string;
  displayName: string;
  password: string;
  inviteCode: string;
  rememberUsername: boolean;
  showPwd: boolean;
  unameStatus: "idle" | "checking" | "available" | "taken" | "invalid";
  unameHint: string;
  pwdStrength: PasswordStrength;
  onUsernameChange: (v: string) => void;
  onDisplayNameChange: (v: string) => void;
  onPasswordChange: (v: string) => void;
  onInviteCodeChange: (v: string) => void;
  onRememberUsernameChange: (checked: boolean) => void;
  onToggleShowPwd: () => void;
  onSubmit: (e: React.FormEvent) => void;
}

export function AuthFormFields(p: AuthFormFieldsProps) {
  const [agreed, setAgreed] = useState(false);
  const [missingConsent, setMissingConsent] = useState(false);
  const needsConsent = p.mode === "register" && !agreed;
  function submit(event: React.FormEvent<HTMLFormElement>) {
    if (!needsConsent) return p.onSubmit(event);
    event.preventDefault();
    setMissingConsent(true);
    event.currentTarget.querySelector<HTMLInputElement>("#pgc-consent")?.focus();
  }
  return (
    <form noValidate onSubmit={submit} aria-busy={p.busy} className="space-y-5">
      <div>
        <label htmlFor="pgc-auth-username" className="mb-1.5 block text-[13px] font-semibold text-ink1">
          用户名
        </label>
        <div className="relative">
          <User className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink2" />
          <input
            id="pgc-auth-username"
            name="username"
            autoCapitalize="none"
            spellCheck={false}
            aria-invalid={p.mode === "register" && (p.unameStatus === "taken" || p.unameStatus === "invalid")}
            aria-describedby={p.mode === "register" && p.unameHint ? "username-hint" : undefined}
            autoComplete="username"
            disabled={p.registrationClosed}
            value={p.username}
            onChange={(e) => p.onUsernameChange(e.target.value)}
            placeholder={p.mode === "login" ? "输入用户名" : "3~32 位字母、数字或下划线"}
            className={`h-11 w-full rounded-lg border bg-panel pl-9 pr-9 text-base text-ink1 outline-none transition-colors sm:text-sm placeholder:text-ink2 focus:ring-2 disabled:opacity-50 ${
              p.mode === "register" && (p.unameStatus === "taken" || p.unameStatus === "invalid")
                ? "border-statusDanger focus:border-statusDanger focus:ring-statusDanger/20"
                : p.mode === "register" && p.unameStatus === "available"
                ? "border-statusSuccess/70 focus:border-statusSuccess focus:ring-statusSuccess/20"
                : "border-line-strong focus:border-optic focus:ring-optic/20"
            }`}
          />
          {p.mode === "register" && p.unameStatus !== "idle" && (
            <span className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2">
              {p.unameStatus === "checking" && <Loader2 className="h-4 w-4 animate-spin text-ink2" />}
              {p.unameStatus === "available" && <CheckCircle2 className="h-4 w-4 text-statusSuccess" />}
              {(p.unameStatus === "taken" || p.unameStatus === "invalid") && (
                <AlertCircle className="h-4 w-4 text-statusDanger" />
              )}
            </span>
          )}
        </div>
        {p.mode === "register" && p.unameHint && (
          <p
            id="username-hint"
            role="status"
            className={`mt-1 text-xs ${
              p.unameStatus === "available"
                ? "text-statusSuccess"
                : p.unameStatus === "taken" || p.unameStatus === "invalid"
                ? "text-statusDanger"
                : "text-ink2"
            }`}
          >
            {p.unameHint}
          </p>
        )}
      </div>

      {p.mode === "register" && (
        <div>
          <label htmlFor="pgc-auth-nickname" className="mb-1.5 block text-[13px] font-semibold text-ink1">
            交易昵称 <span className="font-normal text-ink2">（选填）</span>
          </label>
          <input
            id="pgc-auth-nickname"
            name="display_name"
            autoComplete="nickname"
            disabled={p.registrationClosed}
            value={p.displayName}
            onChange={(e) => p.onDisplayNameChange(e.target.value)}
            placeholder="显示在个人中心的昵称"
            maxLength={32}
            className="h-11 w-full rounded-lg border border-line-strong bg-panel px-3 text-base text-ink1 outline-none transition-colors sm:text-sm placeholder:text-ink2 focus:border-optic focus:ring-2 focus:ring-optic/20 disabled:opacity-50"
          />
        </div>
      )}

      <div>
        <label htmlFor="pgc-auth-password" className="mb-1.5 block text-[13px] font-semibold text-ink1">
          {p.mode === "login" ? "登录密码" : "设置密码"}
        </label>
        <div className="relative">
          <Lock className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink2" />
          <input
            id="pgc-auth-password"
            name="password"
            type={p.showPwd ? "text" : "password"}
            autoComplete={p.mode === "login" ? "current-password" : "new-password"}
            disabled={p.registrationClosed}
            value={p.password}
            onChange={(e) => p.onPasswordChange(e.target.value)}
            placeholder={p.mode === "login" ? "输入密码" : "至少 6 位，可用字母和数字"}
            className="h-11 w-full rounded-lg border border-line-strong bg-panel pl-9 pr-10 text-base text-ink1 outline-none transition-colors sm:text-sm placeholder:text-ink2 focus:border-optic focus:ring-2 focus:ring-optic/20 disabled:opacity-50"
          />
          <button
            type="button"
            onClick={p.onToggleShowPwd}
            aria-label={p.showPwd ? "隐藏密码" : "显示密码"}
            className="absolute right-0 top-1/2 -translate-y-1/2 rounded p-3 text-ink2 transition-colors hover:text-ink1"
          >
            {p.showPwd ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
          </button>
        </div>

        {p.mode === "register" && p.password.length > 0 && (
          <div className="mt-2 space-y-1">
            <div className="grid grid-cols-4 gap-1.5">
              {[1, 2, 3, 4].map((lvl) => (
                <div
                  key={lvl}
                  className={`h-1 rounded-full transition-colors ${
                    lvl <= p.pwdStrength.score ? p.pwdStrength.barClass : "bg-subtle"
                  }`}
                />
              ))}
            </div>
            <div className="flex items-center justify-between text-[11px]">
              <span className="text-ink2">{p.pwdStrength.hint}</span>
              <span className={`font-semibold ${p.pwdStrength.textClass}`}>强度：{p.pwdStrength.label}</span>
            </div>
          </div>
        )}
      </div>

      {p.mode === "login" && (
        <div className="flex items-center justify-between text-[13px]">
          <label className="inline-flex cursor-pointer select-none items-center gap-2 text-ink2 hover:text-ink1">
            <input
              type="checkbox"
              checked={p.rememberUsername}
              onChange={(e) => p.onRememberUsernameChange(e.target.checked)}
              className="h-4 w-4 rounded border-line-strong accent-optic"
            />
            <span>记住用户名</span>
          </label>
          <span className="text-xs text-ink2">仅保存在此设备</span>
        </div>
      )}

      {p.showInviteInput && (
        <div>
          <label htmlFor="pgc-auth-invite" className="mb-1.5 block text-[13px] font-semibold text-ink1">
            注册邀请码 <span className="text-statusDanger">*</span>
          </label>
          <div className="relative">
            <KeyRound className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-gold" />
            <input
              id="pgc-auth-invite"
              name="invite_code"
              disabled={p.registrationClosed}
              value={p.inviteCode}
              onChange={(e) => p.onInviteCodeChange(e.target.value)}
              placeholder="请输入内测邀请码"
              maxLength={64}
              className="font-mono-num h-11 w-full rounded-lg border border-line-strong bg-panel pl-9 pr-3 text-base text-ink1 outline-none transition-colors sm:text-sm placeholder:text-ink2 focus:border-optic focus:ring-2 focus:ring-optic/20 disabled:opacity-50"
            />
          </div>
        </div>
      )}

      {p.mode === "register" && (
        <div className="space-y-1.5 text-xs leading-5">
          <label className="flex cursor-pointer items-start gap-2 text-ink2">
            <input
              id="pgc-consent"
              name="consent"
              type="checkbox"
              required
              disabled={p.busy || p.registrationClosed}
              checked={agreed}
              aria-invalid={missingConsent}
              aria-describedby={missingConsent ? "consent-error" : undefined}
              onChange={(e) => {
                setAgreed(e.target.checked);
                setMissingConsent(false);
              }}
              className="mt-0.5 h-4 w-4 shrink-0 accent-optic"
            />
            <span>
              我已阅读并同意{" "}
              <Link href="/terms" target="_blank" rel="noopener noreferrer" className="text-optic hover:underline">
                服务条款与免责声明
              </Link>
              {" 及 "}
              <Link href="/privacy" target="_blank" rel="noopener noreferrer" className="text-optic hover:underline">
                隐私说明
              </Link>
            </span>
          </label>
          {missingConsent && (
            <p id="consent-error" role="alert" className="text-statusDanger">请先阅读并勾选同意服务条款与隐私说明</p>
          )}
        </div>
      )}

      <button
        type="submit"
        data-ready={!needsConsent}
        disabled={
          p.busy ||
          p.registrationClosed ||
          (p.mode === "login" && p.cooldownSec > 0) ||
          (p.mode === "register" && (p.unameStatus === "taken" || p.unameStatus === "invalid"))
        }
        className={`flex h-11 w-full items-center justify-center gap-2 rounded-lg text-sm font-semibold transition disabled:opacity-45 ${
          needsConsent ? "border border-line-strong bg-subtle text-ink2 hover:text-ink1" : "bg-optic text-[var(--control-ink)] hover:brightness-105"
        }`}
      >
        {p.busy ? (
          <Loader2 className="h-4 w-4 animate-spin" />
        ) : p.mode === "login" ? (
          <LogIn className="h-4 w-4" />
        ) : (
          <UserPlus className="h-4 w-4" />
        )}
        <span>
          {p.busy
            ? p.mode === "login"
              ? "正在登录..."
              : "正在创建账号..."
            : p.mode === "login" && p.cooldownSec > 0
            ? `请 ${p.cooldownSec} 秒后再试`
            : p.registrationClosed
            ? "当前已关闭公开注册"
            : p.mode === "login"
            ? "登录"
            : "注册并进入工作台"}
        </span>
      </button>
      {p.mode === "login" && <p className="text-center text-xs text-ink2">忘记密码？请联系内测管理员重置</p>}
    </form>
  );
}
