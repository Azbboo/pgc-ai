"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import {
  AlertCircle,
  ArrowLeft,
  BellRing,
  CheckCircle2,
  Eye,
  EyeOff,
  Loader2,
  Lock,
  LogIn,
  Moon,
  Sparkles,
  Sun,
  TrendingUp,
  User,
  UserPlus,
  Zap,
} from "lucide-react";
import { PgcBrandBadge } from "@/components/shared/PgcBrandMark";
import { api } from "@/lib/api";
import { sanitizeNextUrl } from "@/lib/authRedirect";
import { useTerminalStore, useAuthStore } from "@/stores/useTerminalStore";

interface PasswordStrength {
  score: 0 | 1 | 2 | 3 | 4;
  label: string;
  barClass: string;
  textClass: string;
  hint: string;
}

function evaluatePasswordStrength(pwd: string): PasswordStrength {
  if (!pwd) {
    return { score: 0, label: "", barClass: "bg-subtle", textClass: "text-ink2", hint: "至少 6 位，建议字母+数字组合" };
  }
  let pts = 0;
  if (pwd.length >= 6) pts += 1;
  if (pwd.length >= 10) pts += 1;
  if (/[a-z]/.test(pwd) && /[A-Z]/.test(pwd)) pts += 1;
  else if (/[a-zA-Z]/.test(pwd) && /\d/.test(pwd)) pts += 1;
  if (/[^a-zA-Z0-9]/.test(pwd) || (/[a-z]/.test(pwd) && /[A-Z]/.test(pwd) && /\d/.test(pwd))) pts += 1;

  const clamped = Math.max(1, Math.min(4, pwd.length < 6 ? 1 : pts)) as 1 | 2 | 3 | 4;
  if (clamped === 1) {
    return { score: 1, label: "偏弱", barClass: "bg-up", textClass: "text-up", hint: "长度至少 6 位，可加入数字提升安全性" };
  }
  if (clamped === 2) {
    return { score: 2, label: "中等", barClass: "bg-gold", textClass: "text-gold", hint: "不错，加入大小写字母或符号会更安全" };
  }
  if (clamped === 3) {
    return { score: 3, label: "较强", barClass: "bg-optic", textClass: "text-optic", hint: "安全性良好，适合实盘账户使用" };
  }
  return { score: 4, label: "极强", barClass: "bg-down", textClass: "text-down", hint: "高强度密码，账户防护稳妥" };
}

/** Realistic A-Share Candlestick Showcase SVG: First-Board Breakout -> Shrinking Pullback to MA5 -> Wave 2 Surge. */
function KlineAtmosphereShowcase() {
  // Hand-crafted A-share OHLC candles (red = up, green = down)
  const candles: Array<{ x: number; o: number; c: number; h: number; l: number; vol: number; tag?: string }> = [
    { x: 26, o: 162, c: 156, h: 150, l: 168, vol: 18 },
    { x: 50, o: 156, c: 160, h: 152, l: 166, vol: 14 },
    { x: 74, o: 160, c: 151, h: 146, l: 163, vol: 22 },
    { x: 98, o: 151, c: 154, h: 147, l: 160, vol: 16 },
    { x: 122, o: 153, c: 142, h: 138, l: 156, vol: 28 },
    { x: 146, o: 142, c: 108, h: 108, l: 144, vol: 52, tag: "早盘硬首板" },
    { x: 170, o: 112, c: 118, h: 104, l: 124, vol: 34 },
    { x: 194, o: 118, c: 123, h: 114, l: 129, vol: 24 },
    { x: 218, o: 123, c: 120, h: 116, l: 128, vol: 19, tag: "缩量回踩5日线" },
    { x: 242, o: 120, c: 104, h: 100, l: 122, vol: 38 },
    { x: 266, o: 104, c: 88, h: 84, l: 108, vol: 45 },
    { x: 290, o: 88, c: 76, h: 72, l: 92, vol: 41 },
    { x: 314, o: 76, c: 82, h: 73, l: 88, vol: 25 },
    { x: 338, o: 81, c: 64, h: 59, l: 84, vol: 48 },
    { x: 362, o: 64, c: 48, h: 44, l: 67, vol: 56, tag: "主升放量突破" },
  ];

  const ma5Points = "26,158 50,157 74,154 98,153 122,147 146,129 170,122 194,121 218,120 242,113 266,102 290,91 314,84 338,75 362,61";
  const ma10Points = "26,164 50,162 74,160 98,158 122,155 146,144 170,136 194,132 218,129 242,124 266,116 290,108 314,101 338,93 362,82";

  return (
    <div className="relative overflow-hidden rounded-xl border border-hairline bg-panel/90 p-4 shadow-2xl backdrop-blur-sm">
      {/* Mini live-style stock bar */}
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2 border-b border-hairline pb-2.5">
        <div className="flex items-center gap-2">
          <span className="h-2 w-2 animate-pulse rounded-full bg-up" />
          <span className="text-xs font-bold text-ink1">主线强势示范 · 首板缩量回踩启动</span>
          <span className="rounded bg-up/15 px-1.5 py-0.5 text-[10px] font-semibold text-up">
            S · 重点盯盘
          </span>
        </div>
        <div className="font-mono-num flex items-center gap-3 text-[11px]">
          <span className="font-bold text-up">+6.84%</span>
          <span className="text-gold">量比 2.15倍</span>
          <span className="hidden text-ink2 sm:inline">盈亏比 2.68:1</span>
        </div>
      </div>

      {/* Crisp SVG K-line + MA5 / MA10 + Low-Buy Zone + Volume */}
      <svg viewBox="0 0 392 225" className="h-[195px] w-full select-none" role="img" aria-label="红涨绿跌K线与均价线走势示意">
        <defs>
          <linearGradient id="pgcAreaGlow" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="rgb(var(--up-rgb))" stopOpacity="0.16" />
            <stop offset="100%" stopColor="rgb(var(--up-rgb))" stopOpacity="0.0" />
          </linearGradient>
          <linearGradient id="pgcGoldZone" x1="0" y1="0" x2="1" y2="0">
            <stop offset="0%" stopColor="rgb(var(--gold-rgb))" stopOpacity="0.06" />
            <stop offset="50%" stopColor="rgb(var(--gold-rgb))" stopOpacity="0.18" />
            <stop offset="100%" stopColor="rgb(var(--gold-rgb))" stopOpacity="0.06" />
          </linearGradient>
        </defs>

        {/* Horizontal gridlines */}
        {[36, 76, 116, 156].map((y) => (
          <line
            key={y}
            x1="8"
            y1={y}
            x2="384"
            y2={y}
            stroke="currentColor"
            className="text-ink2/10"
            strokeWidth="1"
            strokeDasharray="3 4"
          />
        ))}

        {/* Golden pullback low-buy band */}
        <rect x="160" y="114" width="80" height="16" rx="3" fill="url(#pgcGoldZone)" />
        <line
          x1="160"
          y1="122"
          x2="384"
          y2="122"
          stroke="rgb(var(--gold-rgb))"
          strokeWidth="1"
          strokeDasharray="4 3"
          strokeOpacity="0.65"
        />
        <text
          x="380"
          y="119"
          textAnchor="end"
          fill="rgb(var(--gold-rgb))"
          fontSize="9"
          className="font-mono-num"
        >
          均线低吸带
        </text>

        {/* Subtle area fill under MA5 */}
        <polygon points={`26,174 ${ma5Points} 362,174`} fill="url(#pgcAreaGlow)" />

        {/* MA10 Amber-Gold line & MA5 Optic-Blue line */}
        <polyline
          fill="none"
          stroke="rgb(var(--gold-rgb))"
          strokeWidth="1.5"
          strokeLinecap="round"
          strokeLinejoin="round"
          points={ma10Points}
        />
        <polyline
          fill="none"
          stroke="rgb(var(--optic-rgb))"
          strokeWidth="1.8"
          strokeLinecap="round"
          strokeLinejoin="round"
          points={ma5Points}
        />

        {/* Candlesticks & Volume Bars */}
        {candles.map((k, idx) => {
          const isUp = k.c <= k.o; // SVG y smaller = higher price
          const fill = isUp ? "rgb(var(--up-rgb))" : "rgb(var(--down-rgb))";
          const bodyTop = Math.min(k.o, k.c);
          const bodyH = Math.max(3, Math.abs(k.c - k.o));
          const volH = Math.round(k.vol * 0.58);
          return (
            <g key={idx}>
              <line x1={k.x} y1={k.h} x2={k.x} y2={k.l} stroke={fill} strokeWidth="1.4" />
              <rect x={k.x - 5} y={bodyTop} width="10" height={bodyH} rx="1.2" fill={fill} />
              <rect
                x={k.x - 4.5}
                y={216 - volH}
                width="9"
                height={volH}
                rx="1"
                fill={k.tag === "缩量回踩5日线" ? "rgb(var(--gold-rgb))" : fill}
                fillOpacity={k.tag === "缩量回踩5日线" ? "0.8" : "0.42"}
              />
            </g>
          );
        })}

        {/* Crisp signal callouts */}
        <g>
          <rect x="108" y="83" width="66" height="17" rx="4" fill="rgb(var(--up-rgb))" fillOpacity="0.18" />
          <text x="141" y="95" textAnchor="middle" fill="rgb(var(--up-rgb))" fontSize="9.5" fontWeight="700">
            早盘硬首板
          </text>
        </g>
        <g>
          <rect x="181" y="134" width="76" height="17" rx="4" fill="rgb(var(--gold-rgb))" fillOpacity="0.2" />
          <text x="219" y="146" textAnchor="middle" fill="rgb(var(--gold-rgb))" fontSize="9.5" fontWeight="700">
            缩量回踩低吸
          </text>
        </g>
      </svg>

      {/* Bottom Legend */}
      <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-[10.5px] text-ink2">
        <div className="flex items-center gap-3">
          <span className="flex items-center gap-1">
            <span className="inline-block h-0.5 w-3 bg-optic" />
            5日均线
          </span>
          <span className="flex items-center gap-1">
            <span className="inline-block h-0.5 w-3 bg-gold" />
            10日均线
          </span>
          <span className="flex items-center gap-1">
            <span className="inline-block h-2 w-2 rounded-xs bg-up" />
            红涨
          </span>
          <span className="flex items-center gap-1">
            <span className="inline-block h-2 w-2 rounded-xs bg-down" />
            绿跌
          </span>
        </div>
        <span className="font-mono-num text-ink2/80">分时 · 日K · 周K · 月K</span>
      </div>
    </div>
  );
}

export function AuthSplitScreen({ defaultTab = "login" }: { defaultTab?: "login" | "register" }) {
  const router = useRouter();
  const searchParams = useSearchParams();

  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const toggleOpticTheme = useTerminalStore((s) => s.toggleOpticTheme);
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

  // Form states
  const [username, setUsername] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [showPwd, setShowPwd] = useState(false);
  const [showConfirmPwd, setShowConfirmPwd] = useState(false);
  const [busy, setBusy] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  // Real-time username availability state (Register mode)
  const [unameStatus, setUnameStatus] = useState<
    "idle" | "checking" | "available" | "taken" | "invalid"
  >("idle");
  const [unameHint, setUnameHint] = useState("");

  useEffect(() => {
    document.documentElement.setAttribute("data-optic", opticTheme);
  }, [opticTheme]);

  // Keep tab synced if URL param changes
  useEffect(() => {
    if (tabParam === "register") setMode("register");
    else if (tabParam === "login") setMode("login");
  }, [tabParam]);

  // Debounced live username check in register mode
  useEffect(() => {
    if (mode !== "register") {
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
  }, [username, mode]);

  const pwdStrength = useMemo(() => evaluatePasswordStrength(password), [password]);
  const confirmMismatch =
    mode === "register" && confirmPassword.length > 0 && confirmPassword !== password;
  const confirmMatched =
    mode === "register" && confirmPassword.length > 0 && confirmPassword === password && password.length >= 6;

  const switchMode = (nextMode: "login" | "register") => {
    setMode(nextMode);
    setFormError(null);
  };

  const finishAuth = async (u: string, p: string, isRegister: boolean, dn?: string) => {
    setFormError(null);
    setBusy(true);
    try {
      const res = isRegister ? await api.register(u.trim(), p, dn?.trim() || undefined) : await api.login(u.trim(), p);
      setAuth(res.user, res.access_token);

      // Hydrate user's personal workspace data in parallel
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

      pushToast({
        title: isRegister ? "账号创建成功" : "欢迎回来",
        description: `${res.user.display_name}，专属自选、盯盘提醒与复盘计划已同步`,
        tone: "success",
      });
      router.replace(nextUrl);
    } catch (err) {
      setFormError(err instanceof Error ? err.message : "操作失败，请稍后重试");
    } finally {
      setBusy(false);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setFormError(null);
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
      if (password !== confirmPassword) {
        setFormError("两次输入的密码不一致，请重新核对");
        return;
      }
    } else if (!password) {
      setFormError("请输入登录密码");
      return;
    }

    await finishAuth(cleanUser, password, mode === "register", displayName);
  };

  return (
    <div className="flex min-h-screen w-full flex-col bg-app text-ink1 lg:flex-row">
      {/* LEFT 55%: TradingView Pro x Futu Live Atmosphere & Pure Trader Value */}
      <section className="relative hidden flex-col justify-between overflow-hidden border-r border-hairline bg-rail p-8 lg:flex lg:w-[55%] xl:p-12">
        {/* Ambient financial aura */}
        <div
          aria-hidden="true"
          className="pointer-events-none absolute -left-24 -top-24 h-80 w-80 rounded-full bg-optic/10 blur-3xl"
        />
        <div
          aria-hidden="true"
          className="pointer-events-none absolute -bottom-24 right-8 h-80 w-80 rounded-full bg-up/10 blur-3xl"
        />

        {/* Brand Header */}
        <div className="relative z-10 flex items-center justify-between">
          <Link href="/" title="PGC · 永赚资本" className="flex items-center gap-2.5 text-base font-bold tracking-tight text-ink1">
            <PgcBrandBadge size="lg" />
            <span>PGC看盘</span>
            <span className="rounded border border-hairline bg-subtle px-2 py-0.5 text-[11px] font-medium text-ink2">
              A股实盘看盘与AI副驾驶
            </span>
          </Link>
        </div>

        {/* Hero Copy + Live-Style K-Line Card */}
        <div className="relative z-10 mx-auto my-6 w-full max-w-[580px] space-y-6">
          <div className="space-y-2.5">
            <h1 className="text-3xl font-extrabold leading-tight tracking-tight text-ink1 xl:text-[34px]">
              看清主线节奏，
              <span className="text-up">盯住每一次低吸买点</span>
            </h1>
            <p className="text-sm leading-relaxed text-ink2">
              全市场 5,600+ 只 A 股秒搜看盘、温和放量与首板回头选股入池、盘中价格提醒与专属复盘账本，一屏搞定。
            </p>
          </div>

          <KlineAtmosphereShowcase />

          {/* 3 Pure-Chinese Stock-Trader Value Pillars */}
          <div className="grid grid-cols-3 gap-3">
            <div className="rounded-lg border border-hairline bg-panel/75 p-3">
              <TrendingUp className="mb-1.5 h-4 w-4 text-up" />
              <div className="text-xs font-bold text-ink1">全市场多周期看盘</div>
              <p className="mt-1 text-[11px] leading-snug text-ink2">
                拼音首字母秒查个股，近 1~3 年日周月 K 线、均线与筹码峰一屏看清
              </p>
            </div>
            <div className="rounded-lg border border-hairline bg-panel/75 p-3">
              <Sparkles className="mb-1.5 h-4 w-4 text-optic" />
              <div className="text-xs font-bold text-ink1">首板选股与 AI 分级</div>
              <p className="mt-1 text-[11px] leading-snug text-ink2">
                放量启动、早盘首板、缩量回踩自动筛查，大白话讲清值不值得盯
              </p>
            </div>
            <div className="rounded-lg border border-hairline bg-panel/75 p-3">
              <BellRing className="mb-1.5 h-4 w-4 text-gold" />
              <div className="text-xs font-bold text-ink1">盯盘预警与复盘账本</div>
              <p className="mt-1 text-[11px] leading-snug text-ink2">
                自选分组、到价低吸/止损预警、明日交易计划自动随账号同步
              </p>
            </div>
          </div>
        </div>

        {/* Clean Footer */}
        <div className="relative z-10 flex items-center justify-between text-[11px] text-ink2">
          <span>红涨绿跌 · 专注 A 股实战看盘体验</span>
          <span className="font-mono-num">5,660+ A股实盘行情就绪</span>
        </div>
      </section>

      {/* RIGHT 45%: High-Precision Login / Register Panel */}
      <section className="flex flex-1 flex-col justify-between bg-app p-5 sm:p-8 lg:w-[45%] xl:p-12">
        {/* Top Utility Bar */}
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

        {/* Center Auth Form Card */}
        <div className="mx-auto my-8 w-full max-w-[420px]">
          {/* Mobile Compact Brand */}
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

          {/* Context Reason Banner when redirected from a gated feature */}
          {reasonText && (
            <div className="mb-4 flex items-start gap-2 rounded-lg border border-optic/40 bg-optic/10 px-3 py-2.5 text-xs text-ink1">
              <Sparkles className="mt-0.5 h-3.5 w-3.5 shrink-0 text-optic" />
              <div>
                <div className="font-semibold text-optic">{reasonText}</div>
                <div className="mt-0.5 text-[11px] text-ink2">完成登录后将自动返回你刚才浏览的页面</div>
              </div>
            </div>
          )}

          {/* Already Logged-in Quick Notice */}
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

          {/* Segmented Mode Tabs */}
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

          {/* Inline Error Alert */}
          {formError && (
            <div
              role="alert"
              className="mb-4 flex items-start gap-2 rounded-lg border border-up/50 bg-up/10 px-3 py-2.5 text-xs text-up"
            >
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{formError}</span>
            </div>
          )}

          <form onSubmit={handleSubmit} className="space-y-4">
            {/* Username Field */}
            <div>
              <label htmlFor="pgc-auth-username" className="mb-1.5 block text-xs font-medium text-ink1">
                用户名
              </label>
              <div className="relative">
                <User className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink2" />
                <input
                  id="pgc-auth-username"
                  autoComplete="username"
                  value={username}
                  onChange={(e) => {
                    setUsername(e.target.value);
                    if (formError) setFormError(null);
                  }}
                  placeholder={mode === "login" ? "请输入用户名（如 trader）" : "3~32 位字母、数字或下划线"}
                  className={`h-10 w-full rounded-lg border bg-panel pl-9 pr-9 text-sm text-ink1 outline-none transition-colors placeholder:text-ink2/60 ${
                    mode === "register" && (unameStatus === "taken" || unameStatus === "invalid")
                      ? "border-up focus:border-up"
                      : mode === "register" && unameStatus === "available"
                      ? "border-down/70 focus:border-down"
                      : "border-hairline focus:border-optic"
                  }`}
                />
                {mode === "register" && unameStatus !== "idle" && (
                  <span className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2">
                    {unameStatus === "checking" && <Loader2 className="h-4 w-4 animate-spin text-ink2" />}
                    {unameStatus === "available" && <CheckCircle2 className="h-4 w-4 text-down" />}
                    {(unameStatus === "taken" || unameStatus === "invalid") && (
                      <AlertCircle className="h-4 w-4 text-up" />
                    )}
                  </span>
                )}
              </div>
              {mode === "register" && unameHint && (
                <p
                  className={`mt-1 text-[11px] ${
                    unameStatus === "available"
                      ? "text-down"
                      : unameStatus === "taken" || unameStatus === "invalid"
                      ? "text-up"
                      : "text-ink2"
                  }`}
                >
                  {unameHint}
                </p>
              )}
            </div>

            {/* Optional Display Name in Register Mode */}
            {mode === "register" && (
              <div>
                <label htmlFor="pgc-auth-nickname" className="mb-1.5 block text-xs font-medium text-ink1">
                  交易昵称 <span className="font-normal text-ink2">（选填）</span>
                </label>
                <input
                  id="pgc-auth-nickname"
                  value={displayName}
                  onChange={(e) => setDisplayName(e.target.value)}
                  placeholder="例如：主线龙头猎手"
                  maxLength={32}
                  className="h-10 w-full rounded-lg border border-hairline bg-panel px-3 text-sm text-ink1 outline-none transition-colors placeholder:text-ink2/60 focus:border-optic"
                />
              </div>
            )}

            {/* Password Field with Eye Toggle */}
            <div>
              <label htmlFor="pgc-auth-password" className="mb-1.5 block text-xs font-medium text-ink1">
                {mode === "login" ? "登录密码" : "设置密码"}
              </label>
              <div className="relative">
                <Lock className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink2" />
                <input
                  id="pgc-auth-password"
                  type={showPwd ? "text" : "password"}
                  autoComplete={mode === "login" ? "current-password" : "new-password"}
                  value={password}
                  onChange={(e) => {
                    setPassword(e.target.value);
                    if (formError) setFormError(null);
                  }}
                  placeholder={mode === "login" ? "请输入密码" : "至少 6 位，建议字母+数字组合"}
                  className="h-10 w-full rounded-lg border border-hairline bg-panel pl-9 pr-10 text-sm text-ink1 outline-none transition-colors placeholder:text-ink2/60 focus:border-optic"
                />
                <button
                  type="button"
                  onClick={() => setShowPwd((v) => !v)}
                  aria-label={showPwd ? "隐藏密码" : "显示密码"}
                  className="absolute right-2.5 top-1/2 -translate-y-1/2 rounded p-1 text-ink2 hover:text-ink1"
                >
                  {showPwd ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                </button>
              </div>

              {/* 4-Bar Password Strength Meter in Register Mode */}
              {mode === "register" && password.length > 0 && (
                <div className="mt-2 space-y-1">
                  <div className="grid grid-cols-4 gap-1.5">
                    {[1, 2, 3, 4].map((lvl) => (
                      <div
                        key={lvl}
                        className={`h-1 rounded-full transition-colors ${
                          lvl <= pwdStrength.score ? pwdStrength.barClass : "bg-subtle"
                        }`}
                      />
                    ))}
                  </div>
                  <div className="flex items-center justify-between text-[11px]">
                    <span className="text-ink2">{pwdStrength.hint}</span>
                    <span className={`font-semibold ${pwdStrength.textClass}`}>强度：{pwdStrength.label}</span>
                  </div>
                </div>
              )}
            </div>

            {/* Confirm Password Field in Register Mode */}
            {mode === "register" && (
              <div>
                <label htmlFor="pgc-auth-confirm" className="mb-1.5 block text-xs font-medium text-ink1">
                  确认密码
                </label>
                <div className="relative">
                  <Lock className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink2" />
                  <input
                    id="pgc-auth-confirm"
                    type={showConfirmPwd ? "text" : "password"}
                    autoComplete="new-password"
                    value={confirmPassword}
                    onChange={(e) => {
                      setConfirmPassword(e.target.value);
                      if (formError) setFormError(null);
                    }}
                    placeholder="请再次输入密码确认"
                    className={`h-10 w-full rounded-lg border bg-panel pl-9 pr-10 text-sm text-ink1 outline-none transition-colors placeholder:text-ink2/60 ${
                      confirmMismatch
                        ? "border-up focus:border-up"
                        : confirmMatched
                        ? "border-down/70 focus:border-down"
                        : "border-hairline focus:border-optic"
                    }`}
                  />
                  <button
                    type="button"
                    onClick={() => setShowConfirmPwd((v) => !v)}
                    aria-label={showConfirmPwd ? "隐藏确认密码" : "显示确认密码"}
                    className="absolute right-2.5 top-1/2 -translate-y-1/2 rounded p-1 text-ink2 hover:text-ink1"
                  >
                    {showConfirmPwd ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                  </button>
                </div>
                {confirmMismatch && (
                  <p className="mt-1 flex items-center gap-1 text-[11px] text-up">
                    <AlertCircle className="h-3 w-3" />
                    两次输入的密码不一致
                  </p>
                )}
                {confirmMatched && (
                  <p className="mt-1 flex items-center gap-1 text-[11px] text-down">
                    <CheckCircle2 className="h-3 w-3" />
                    两次密码输入一致
                  </p>
                )}
              </div>
            )}

            {/* Primary Submit Button */}
            <button
              type="submit"
              disabled={
                busy ||
                (mode === "register" &&
                  (unameStatus === "taken" || unameStatus === "invalid" || confirmMismatch))
              }
              className="flex h-10 w-full items-center justify-center gap-2 rounded-lg bg-optic text-sm font-bold text-slate-950 transition-opacity hover:opacity-90 disabled:opacity-45"
            >
              {busy ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : mode === "login" ? (
                <LogIn className="h-4 w-4" />
              ) : (
                <UserPlus className="h-4 w-4" />
              )}
              <span>
                {busy
                  ? mode === "login"
                    ? "正在登录..."
                    : "正在创建账号..."
                  : mode === "login"
                  ? "登录并进入工作台"
                  : "创建账号并进入工作台"}
              </span>
            </button>
          </form>

          {/* Divider + One-Click Demo Account */}
          <div className="my-5 flex items-center gap-3 text-[11px] text-ink2">
            <span className="h-px flex-1 bg-hairline" />
            <span>快速体验</span>
            <span className="h-px flex-1 bg-hairline" />
          </div>

          <button
            type="button"
            disabled={busy}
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

        {/* Bottom Footnote */}
        <div className="text-center text-[11px] text-ink2/80">
          不登录亦可自由浏览全市场真实行情与个股 K 线，登录后开启个人自选、提醒与 AI 副驾驶同步
        </div>
      </section>
    </div>
  );
}
