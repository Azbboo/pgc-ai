"use client";

import { PrivacyCover } from "@/components/layout/PrivacyControls";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { AlertCircle, ArrowLeft, Moon, ShieldAlert, Sun } from "lucide-react";
import { PgcBrandMark } from "@/components/shared/PgcBrandMark";
import { request } from "@/lib/httpClient";
import { api, ApiError } from "@/lib/api";
import { PATH_TO_VIEW } from "@/lib/routes";
import { sanitizeNextUrl } from "@/lib/authRedirect";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { AuthFormFields } from "./AuthFormFields";
import { AuthHeroColumn, evaluatePasswordStrength } from "./AuthHeroShowcase";

const REMEMBERED_USERNAME_KEY = "pgc_remembered_username";

function readRememberedUsername(): string {
  if (typeof window === "undefined") return "";
  try {
    return window.localStorage.getItem(REMEMBERED_USERNAME_KEY) ?? "";
  } catch {
    return "";
  }
}

function writeRememberedUsername(val: string | null): void {
  if (typeof window === "undefined") return;
  try {
    if (val) window.localStorage.setItem(REMEMBERED_USERNAME_KEY, val);
    else window.localStorage.removeItem(REMEMBERED_USERNAME_KEY);
  } catch {
    // Ignore storage errors in private browsing mode
  }
}

export function AuthSplitScreen({ defaultTab = "login" }: { defaultTab?: "login" | "register" }) {
  const router = useRouter();
  const searchParams = useSearchParams();

  const hiddenAccount = useTerminalStore((s) => s.hideIdentity);
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const toggleOpticTheme = useTerminalStore((s) => s.toggleOpticTheme);
  const visualStyle = useTerminalStore((s) => s.visualStyle);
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
  const guestHref = PATH_TO_VIEW[nextUrl.split(/[?#]/)[0]] ? nextUrl : "/";
  const reasonText = searchParams.get("reason");

  const [mode, setMode] = useState<"login" | "register">(
    tabParam === "register" ? "register" : tabParam === "login" ? "login" : defaultTab
  );

  const [registrationMode, setRegistrationMode] = useState<"open" | "invite_only" | "closed">("invite_only");
  const [inviteRequired, setInviteRequired] = useState(true);
  const [allowGuest, setAllowGuest] = useState(false);

  const [username, setUsername] = useState("");
  const [rememberUsername, setRememberUsername] = useState(true);
  const [displayName, setDisplayName] = useState("");
  const [password, setPassword] = useState("");
  const [inviteCode, setInviteCode] = useState("");
  const [showPwd, setShowPwd] = useState(false);
  const [busy, setBusy] = useState(false);
  const [gift, setGift] = useState<{ name: string; days: number }>();
  const [formError, setFormError] = useState<string | null>(null);
  const [cooldownSec, setCooldownSec] = useState(0);

  const [unameStatus, setUnameStatus] = useState<"idle" | "checking" | "available" | "taken" | "invalid">(
    "idle"
  );
  const [unameHint, setUnameHint] = useState("");

  useEffect(() => {
    const saved = readRememberedUsername();
    if (saved) {
      setUsername(saved);
      setRememberUsername(true);
    }
  }, []);

  useEffect(() => {
    const root = document.documentElement;
    root.setAttribute("data-optic", opticTheme);
    root.setAttribute("data-style", visualStyle);
    root.setAttribute("data-color-scheme", colorScheme);
  }, [opticTheme, colorScheme, visualStyle]);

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
        setInviteRequired(cfg.invite_required || m === "invite_only");
        setAllowGuest(cfg.allow_guest_workspace === true);
      })
      .catch(() => {
        // Keep the invite-only form while the server is offline.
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
    if (mode !== "register" || registrationMode !== "open") {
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

  useEffect(() => {
    setGift(undefined);
    if (mode !== "register" || registrationClosed) return;
    const controller = new AbortController();
    void request<{ name: string; days: number }>("/auth/signup-benefit", {
      signal: controller.signal,
      skipAuthRefresh: true,
    })
      .then((item) => {
        if (!controller.signal.aborted && item.days > 0) setGift(item);
      })
      .catch(() => undefined);
    return () => controller.abort();
  }, [mode, registrationClosed]);

  const switchMode = (nextMode: "login" | "register") => {
    setMode(nextMode);
    setShowPwd(false);
    setFormError(null);
  };

  const finishAuth = async (u: string, p: string, isRegister: boolean, dn?: string, inv?: string) => {
    setFormError(null);
    setBusy(true);
    try {
      const cleanU = u.trim();
      const res = isRegister
        ? await api.register(cleanU, p, dn?.trim() || undefined, inv?.trim() || undefined)
        : await api.login(cleanU, p);

      if (rememberUsername) writeRememberedUsername(cleanU);
      else writeRememberedUsername(null);

      setAuth(res.user, res.access_token);

      const [rb, wl, rules, pool] = await Promise.allSettled([
        api.getRiskBook(res.access_token),
        api.getWatchlist(res.access_token),
        api.getMonitorRules(res.access_token),
        api.getResearchPool(res.access_token),
      ]);
      if (useAuthStore.getState().accessToken !== res.access_token) return;
      if (rb.status === "fulfilled" && rb.value.user_id === res.user.user_id) applyRiskBook(rb.value);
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

      const title = isRegister ? "账号创建成功" : "欢迎回来";
      const incomplete =
        rb.status !== "fulfilled" ||
        rb.value.user_id !== res.user.user_id ||
        wl.status !== "fulfilled" ||
        rules.status !== "fulfilled" ||
        pool.status !== "fulfilled";
      pushToast(
        incomplete
          ? { title, description: "部分个人资料暂时无法读取，进入工作台后将重试。", tone: "warn" }
          : { title, tone: "success" }
      );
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

  if (hiddenAccount) return <PrivacyCover field="hideIdentity" standalone />;

  return (
    <main className="flex min-h-dvh w-full bg-app text-ink1">
      <AuthHeroColumn />

      <section className="flex min-w-0 flex-1 flex-col px-5 py-5 sm:px-8 lg:py-7 xl:px-12 xl:py-9">
        <nav aria-label="看盘入口" className="flex items-center gap-2 whitespace-nowrap sm:gap-3">
          <Link
            href="/"
            aria-label="PGC 看盘"
            className="mr-auto flex items-center gap-1 text-base font-extrabold tracking-tight lg:hidden"
          >
            <PgcBrandMark size={30} />
            <span className="hidden min-[360px]:inline">PGC 看盘</span>
          </Link>
          {allowGuest ? (
            <Link
              href={guestHref}
              className="inline-flex items-center gap-1.5 text-[13px] text-ink2 hover:text-optic lg:mr-auto"
            >
              <ArrowLeft size={15} />
              游客看盘
            </Link>
          ) : (
            <span className="text-ink2">私人投研工作台</span>
          )}
          <Link href="/about" className="text-[13px] text-ink2 hover:text-optic lg:hidden">
            了解产品
          </Link>
          <button
            type="button"
            onClick={toggleOpticTheme}
            title="切换深色 / 浅色看盘主题"
            className="desk-button"
          >
            {opticTheme === "midnight" ? <Sun size={17} /> : <Moon size={17} />}
          </button>
        </nav>

        <div className="mx-auto flex w-full max-w-[368px] flex-1 flex-col justify-center py-10">
          <div className="mb-7">
            <h1 className="text-[28px] font-bold tracking-tight" aria-live="polite">
              {mode === "login" ? "登录工作台" : showInviteInput ? "凭邀请码注册" : "创建看盘账户"}
            </h1>
            {!authUser && !registrationClosed && (
              <p className="mt-2 break-words text-[13px] leading-relaxed text-ink2">
                {reasonText ||
                  (mode === "login"
                    ? "登录后继续跟踪自选、研究计划和盯盘提醒。"
                    : showInviteInput
                      ? "请使用管理员发放的注册邀请码。会员兑换码在登录后使用。"
                      : "创建自选分组，设置价格提醒，保存复盘记录。")}
                {reasonText && <span className="block">完成后将返回刚才的页面。</span>}
              </p>
            )}
          </div>

          {authUser && (
            <div className="mb-4 flex items-center justify-between gap-2 rounded-lg border border-statusSuccess/40 bg-statusSuccess/10 px-3 py-2 text-xs">
              <span className="text-ink1">
                当前已登录 <b>{authUser.display_name}</b>
              </span>
              <Link href={nextUrl} className="font-semibold text-optic hover:underline">
                直接进入
              </Link>
            </div>
          )}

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
              className="mb-4 flex items-start gap-2 rounded-lg border border-statusDanger/50 bg-statusDanger/10 px-3 py-2.5 text-xs text-statusDanger"
            >
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{formError}</span>
            </div>
          )}

          {gift && mode === "register" && !registrationClosed && (
            <p role="status" className="mb-3 rounded-lg bg-optic/10 px-3 py-2 text-xs text-optic">
              注册赠送{gift.name}体验 {gift.days} 天，到期不扣费
            </p>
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
            rememberUsername={rememberUsername}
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
            onRememberUsernameChange={(checked) => {
              setRememberUsername(checked);
              if (!checked) writeRememberedUsername(null);
            }}
            onToggleShowPwd={() => setShowPwd((v) => !v)}
            onSubmit={handleSubmit}
          />

          <div className="mt-6 flex items-center justify-center gap-2 text-[13px] text-ink2">
            {mode === "login" ? "还没有账户？" : "已有账户？"}
            <button
              type="button"
              disabled={busy}
              onClick={() => switchMode(mode === "login" ? "register" : "login")}
              className="py-1.5 font-semibold text-optic hover:underline"
            >
              {mode === "login"
                ? registrationMode === "invite_only"
                  ? "受邀注册"
                  : "新用户注册"
                : "账号登录"}
            </button>
          </div>
        </div>
      </section>
    </main>
  );
}
