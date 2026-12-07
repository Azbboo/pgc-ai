"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import {
  AlertCircle,
  ArrowLeft,
  Moon,
  ShieldAlert,
  Sparkles,
  Sun,
  Zap,
} from "lucide-react";
import { PgcBrandBadge } from "@/components/shared/PgcBrandMark";
import { api, ApiError } from "@/lib/api";
import { sanitizeNextUrl } from "@/lib/authRedirect";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { AuthFormFields } from "./AuthFormFields";
import { AuthHeroColumn, evaluatePasswordStrength } from "./AuthHeroShowcase";

export function AuthSplitScreen({ defaultTab = "login" }: { defaultTab?: "login" | "register" }) {
  const router = useRouter();
  const searchParams = useSearchParams();

  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const toggleOpticTheme = useTerminalStore((s) => s.toggleOpticTheme);
  const colorScheme = useTerminalStore((s) => s.colorScheme);
  const authUser = useAuthStore((s) => s.authUser);
  const setAuth = useAuthStore((s) => s.setAuth);
  const applyRiskBook = useTerminalStore((s) => s.applyRiskBook);
  const setWatchlist = useTerminalStore((s) => s.setWatchlist);
  const setMonitorRules = useTerminalStore((s) => s.setMonitorRules);
  const setResearchPool = useTerminalStore((s) => s.setResearchPool);
  const pushToast = useTerminalStore((s) => s.pushToast);

  const tabParam = searchParams.get("tab");
  const nextUrl = sanitizeNextUrl(searchParams.get("next"));
  const reasonText = searchParams.get("reason");

  const [mode, setMode] = useState<"login" | "register">(
    tabParam === "register" ? "register" : tabParam === "login" ? "login" : defaultTab
  );

  // Dynamic registration mode from backend /auth/public-config
  const [registrationMode, setRegistrationMode] = useState<"open" | "invite_only" | "closed">("open");
  const [inviteRequired, setInviteRequired] = useState(false);

  // Form states
  const [username, setUsername] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [password, setPassword] = useState("");
  const [inviteCode, setInviteCode] = useState("");
  const [showPwd, setShowPwd] = useState(false);
  const [busy, setBusy] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [cooldownSec, setCooldownSec] = useState(0);

  // Real-time username availability state (Register mode)
  const [unameStatus, setUnameStatus] = useState<
    "idle" | "checking" | "available" | "taken" | "invalid"
  >("idle");
  const [unameHint, setUnameHint] = useState("");

  useEffect(() => {
    const root = document.documentElement;
    root.setAttribute("data-optic", opticTheme);
    root.setAttribute("data-color-scheme", colorScheme);
  }, [opticTheme, colorScheme]);

  useEffect(() => {
    if (tabParam === "register") setMode("register");
    else if (tabParam === "login") setMode("login");
  }, [tabParam]);

  useEffect(() => {
    let alive = true;
    api
      .publicConfig()
      .then((cfg) => {
        if (!alive) return;
        const m = cfg.registration_mode;
        if (m === "invite_only" || m === "closed" || m === "open") {
          setRegistrationMode(m);
        }
        setInviteRequired(Boolean(cfg.invite_required));
      })
      .catch(() => {
        // Default to open when offline
      });
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    if (cooldownSec <= 0) return;
    const timer = window.setInterval(() => {
      setCooldownSec((prev) => (prev <= 1 ? 0 : prev - 1));
    }, 1000);
    return () => window.clearInterval(timer);
  }, [cooldownSec]);

  useEffect(() => {
    if (mode !== "register" || registrationMode === "closed") {
      setUnameStatus("idle");
      setUnameHint("");
      return;
    }
    const clean = username.trim();
    if (!clean) {
      setUnameStatus("idle");
      setUnameHint("");
      return;
    }
    if (clean.length < 3) {
      setUnameStatus("invalid");
      setUnameHint("用户名至少需要 3 位字符");
      return;
    }
    setUnameStatus("checking");
    setUnameHint("正在校验用户名可用性...");
    let alive = true;
    const timer = window.setTimeout(() => {
      api
        .checkUsername(clean)
        .then((res) => {
          if (!alive) return;
          if (!res.valid) {
            setUnameStatus("invalid");
            setUnameHint(res.message);
          } else if (res.available) {
            setUnameStatus("available");
            setUnameHint(res.message);
          } else {
            setUnameStatus("taken");
            setUnameHint(res.message);
          }
        })
        .catch(() => {
          if (alive) {
            setUnameStatus("idle");
            setUnameHint("");
          }
        });
    }, 280);
    return () => {
      alive = false;
      window.clearTimeout(timer);
    };
  }, [username, mode, registrationMode]);

  const pwdStrength = useMemo(() => evaluatePasswordStrength(password), [password]);
  const showInviteInput = mode === "register" && (registrationMode === "invite_only" || inviteRequired);
  const registrationClosed = mode === "register" && registrationMode === "closed";

  const switchMode = (nextMode: "login" | "register") => {
    setMode(nextMode);
    setFormError(null);
  };

  const finishAuth = async (
    u: string,
    p: string,
    isRegister: boolean,
    dn?: string,
    inv?: string
  ) => {
    setFormError(null);
    setBusy(true);
    try {
      const res = isRegister
        ? await api.register(u.trim(), p, dn?.trim() || undefined, inv?.trim() || undefined)
        : await api.login(u.trim(), p);
      setAuth(res.user, res.access_token);

      const [rb, wl, rules, pool] = await Promise.allSettled([
        api.getRiskBook(res.access_token),
        api.getWatchlist(res.access_token),
        api.getMonitorRules(res.access_token),
        api.getResearchPool(res.access_token),
      ]);
      if (rb.status === "fulfilled") applyRiskBook(rb.value);
      if (wl.status === "fulfilled") setWatchlist(wl.value.groups, wl.value.items);
      if (rules.status === "fulfilled") setMonitorRules(rules.value);
      if (pool.status === "fulfilled") setResearchPool(pool.value);

      if (res.user.must_change_password) {
        pushToast({
          title: "请先修改临时密码",
          description: "当前为管理员重置的临时密码，请及时完成密码更新",
          tone: "warn",
        });
        router.replace("/account?tab=security&force_pwd=1");
        return;
      }

      pushToast({
        title: isRegister ? "账号创建成功" : "欢迎回来",
        description: `${res.user.display_name}，专属自选、盯盘提醒与复盘计划已同步`,
        tone: "success",
      });
      router.replace(nextUrl);
    } catch (err) {
      if (err instanceof ApiError && err.status === 429) {
        const waitSec = err.retryAfter && err.retryAfter > 0 ? err.retryAfter : 60;
        setCooldownSec(waitSec);
        setFormError(err.message || `登录失败次数过多，请 ${waitSec} 秒后再试`);
      } else {
        setFormError(err instanceof Error ? err.message : "操作失败，请稍后重试");
      }
    } finally {
      setBusy(false);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setFormError(null);

    if (registrationClosed) {
      setFormError("公开注册已关闭，当前仅限管理员邀请开通账号");
      return;
    }
    if (mode === "login" && cooldownSec > 0) {
      setFormError(`登录尝试过于频繁，请 ${cooldownSec} 秒后再试`);
      return;
    }

    const cleanUser = username.trim();
    if (!cleanUser) {
      setFormError("请输入用户名");
      return;
    }
    if (mode === "register") {
      if (cleanUser.length < 3 || cleanUser.length > 32) {
        setFormError("用户名长度需在 3~32 位之间");
        return;
      }
      if (unameStatus === "taken" || unameStatus === "invalid") {
        setFormError(unameHint || "该用户名不可用，请修改后再试");
        return;
      }
      if (password.length < 6) {
        setFormError("登录密码至少需要 6 位");
        return;
      }
      if (showInviteInput && !inviteCode.trim()) {
        setFormError("当前为邀请注册模式，请输入邀请码");
        return;
      }
    } else if (!password) {
      setFormError("请输入登录密码");
      return;
    }

    await finishAuth(cleanUser, password, mode === "register", displayName, inviteCode);
  };

  return (
    <div className="flex min-h-screen w-full flex-col bg-app text-ink1 lg:flex-row">
      <AuthHeroColumn />

      <section className="flex flex-1 flex-col justify-between bg-app p-5 sm:p-8 lg:w-[45%] xl:p-12">
        <div className="flex items-center justify-between">
          <Link
            href={nextUrl}
            className="inline-flex items-center gap-1.5 rounded-md border border-hairline bg-panel px-2.5 py-1.5 text-xs font-medium text-ink2 transition-colors hover:border-optic/60 hover:text-ink1"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            返回看盘（游客浏览）
          </Link>

          <button
            type="button"
            onClick={toggleOpticTheme}
            title="切换深色 / 浅色看盘主题"
            className="flex h-8 w-8 items-center justify-center rounded-md border border-hairline bg-panel text-ink2 transition-colors hover:border-optic/60 hover:text-ink1"
          >
            {opticTheme === "midnight" ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
          </button>
        </div>

        <div className="mx-auto my-8 w-full max-w-[420px]">
          <div className="mb-5 flex items-center gap-2 lg:hidden">
            <PgcBrandBadge size="md" />
            <span className="text-base font-bold text-ink1">PGC看盘</span>
            <span className="text-xs text-ink2">· A股实盘工作台</span>
          </div>

          <div className="mb-5">
            <h2 className="text-2xl font-bold tracking-tight text-ink1">
              {mode === "login" ? "欢迎回到实盘工作台" : "创建你的个人交易账户"}
            </h2>
            <p className="mt-1 text-xs text-ink2">
              {mode === "login"
                ? "登录后同步自选股分组、实时盯盘规则、AI 副驾驶与复盘计划"
                : "30 秒开通专属看盘空间，保存你的选股研究池、提醒规则与复盘账本"}
            </p>
          </div>

          {reasonText && (
            <div className="mb-4 flex items-start gap-2 rounded-lg border border-optic/40 bg-optic/10 px-3 py-2.5 text-xs text-ink1">
              <Sparkles className="mt-0.5 h-3.5 w-3.5 shrink-0 text-optic" />
              <div>
                <div className="font-semibold text-optic">{reasonText}</div>
                <div className="mt-0.5 text-[11px] text-ink2">完成登录后将自动返回你刚才浏览的页面</div>
              </div>
            </div>
          )}

          {authUser && (
            <div className="mb-4 flex items-center justify-between gap-2 rounded-lg border border-down/40 bg-down/10 px-3 py-2 text-xs">
              <span className="text-ink1">
                当前已登录 <b>{authUser.display_name}</b>
              </span>
              <Link href={nextUrl} className="font-semibold text-optic hover:underline">
                直接进入工作台 →
              </Link>
            </div>
          )}

          <div className="mb-5 grid grid-cols-2 gap-1 rounded-lg border border-hairline bg-subtle p-1 text-xs">
            <button
              type="button"
              onClick={() => switchMode("login")}
              className={`rounded-md py-2 font-semibold transition-all ${
                mode === "login" ? "bg-panel text-ink1 shadow-sm" : "text-ink2 hover:text-ink1"
              }`}
            >
              账号登录
            </button>
            <button
              type="button"
              onClick={() => switchMode("register")}
              className={`rounded-md py-2 font-semibold transition-all ${
                mode === "register" ? "bg-panel text-ink1 shadow-sm" : "text-ink2 hover:text-ink1"
              }`}
            >
              新用户注册
            </button>
          </div>

          {registrationClosed && (
            <div className="mb-4 flex items-start gap-2 rounded-lg border border-gold/50 bg-gold/10 px-3 py-2.5 text-xs text-gold">
              <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" />
              <div>
                <div className="font-semibold">公开注册已关闭</div>
                <div className="mt-0.5 text-[11px] text-ink2">
                  当前仅限管理员邀请开通账号，已有账户可直接切换至「账号登录」。
                </div>
              </div>
            </div>
          )}

          {formError && (
            <div
              role="alert"
              className="mb-4 flex items-start gap-2 rounded-lg border border-up/50 bg-up/10 px-3 py-2.5 text-xs text-up"
            >
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{formError}</span>
            </div>
          )}

          <AuthFormFields
            mode={mode}
            registrationClosed={registrationClosed}
            showInviteInput={showInviteInput}
            busy={busy}
            cooldownSec={cooldownSec}
            username={username}
            displayName={displayName}
            password={password}
            inviteCode={inviteCode}
            showPwd={showPwd}
            unameStatus={unameStatus}
            unameHint={unameHint}
            pwdStrength={pwdStrength}
            onUsernameChange={(v) => {
              setUsername(v);
              if (formError) setFormError(null);
            }}
            onDisplayNameChange={setDisplayName}
            onPasswordChange={(v) => {
              setPassword(v);
              if (formError) setFormError(null);
            }}
            onInviteCodeChange={(v) => {
              setInviteCode(v);
              if (formError) setFormError(null);
            }}
            onToggleShowPwd={() => setShowPwd((v) => !v)}
            onSubmit={handleSubmit}
          />

          <div className="my-5 flex items-center gap-3 text-[11px] text-ink2">
            <span className="h-px flex-1 bg-hairline" />
            <span>快速体验</span>
            <span className="h-px flex-1 bg-hairline" />
          </div>

          <button
            type="button"
            disabled={busy || cooldownSec > 0}
            onClick={() => void finishAuth("trader", "pgc2026", false)}
            className="flex h-10 w-full items-center justify-center gap-2 rounded-lg border border-gold/50 bg-gold/10 text-xs font-semibold text-gold transition-colors hover:bg-gold/20 disabled:opacity-50"
          >
            <Zap className="h-4 w-4" />
            一键体验演示账号（内置自选、盯盘提醒与复盘账本）
          </button>

          <div className="mt-5 text-center text-xs text-ink2">
            {mode === "login" ? (
              <>
                还没有专属看盘账户？{" "}
                <button
                  type="button"
                  onClick={() => switchMode("register")}
                  className="font-semibold text-optic hover:underline"
                >
                  立即免费注册
                </button>
              </>
            ) : (
              <>
                已经有交易账户了？{" "}
                <button
                  type="button"
                  onClick={() => switchMode("login")}
                  className="font-semibold text-optic hover:underline"
                >
                  直接账号登录
                </button>
              </>
            )}
          </div>
        </div>

        <div className="text-center text-[11px] text-ink2/80">
          不登录亦可自由浏览全市场真实行情与个股 K 线，登录后开启个人自选、提醒与 AI 副驾驶同步
        </div>
      </section>
    </div>
  );
}
