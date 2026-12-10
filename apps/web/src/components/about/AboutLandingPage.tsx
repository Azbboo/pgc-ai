"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { MotionConfig, motion } from "motion/react";
import { Activity, ArrowRight, Moon, ShieldCheck, Sun } from "lucide-react";
import { PgcBrandBadge } from "@/components/shared/PgcBrandMark";
import { TerminalPreviewSlices } from "@/components/showcase/TerminalPreviewSlices";
import { api } from "@/lib/api";
import {
  hasSessionHint,
  setSessionHint,
  useAuthStore,
  useTerminalStore,
} from "@/stores/useTerminalStore";
import {
  AnimatedMetricValue,
  RevealBlock,
  ScrollProgressBeam,
  SpotlightCard,
} from "./AboutMotionPrimitives";
import { AboutSections } from "./AboutSections";
import { EmotionMoodPlayground, type MoodStageKey } from "./EmotionMoodPlayground";

interface LiveHeartbeat {
  latestTradeDate: string;
  tradingDaysCount: number;
  isLive: boolean;
}

const MOOD_AURORA_STYLE: Record<MoodStageKey, { left: string; right: string }> = {
  ice: { left: "bg-optic/20", right: "bg-optic/10" },
  start: { left: "bg-gold/15", right: "bg-optic/15" },
  ferment: { left: "bg-up/20", right: "bg-gold/15" },
  climax: { left: "bg-purpleWarn/20", right: "bg-up/15" },
  ebb: { left: "bg-down/15", right: "bg-optic/10" },
};

export function AboutLandingPage() {
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const toggleOpticTheme = useTerminalStore((s) => s.toggleOpticTheme);
  const colorScheme = useTerminalStore((s) => s.colorScheme);
  const authUser = useAuthStore((s) => s.authUser);
  const accessToken = useAuthStore((s) => s.accessToken);
  const setAuth = useAuthStore((s) => s.setAuth);

  const [heartbeat, setHeartbeat] = useState<LiveHeartbeat | null>(null);
  const [activeMood, setActiveMood] = useState<MoodStageKey>("start");

  // Hydrate authenticated session silently when opening /about in a fresh tab
  useEffect(() => {
    if (accessToken || !hasSessionHint()) return;
    let alive = true;
    api
      .refreshSession()
      .then((res) => {
        if (alive && res.access_token) {
          setAuth(res.user, res.access_token);
        }
      })
      .catch(() => {
        if (alive) setSessionHint(false);
      });
    return () => {
      alive = false;
    };
  }, [accessToken, setAuth]);

  useEffect(() => {
    const root = document.documentElement;
    root.setAttribute("data-optic", opticTheme);
    root.setAttribute("data-color-scheme", colorScheme);
  }, [opticTheme, colorScheme]);

  useEffect(() => {
    const root = document.documentElement;
    const prev = root.getAttribute("data-mood") || "start";
    root.setAttribute("data-mood", activeMood);
    return () => {
      root.setAttribute("data-mood", prev);
    };
  }, [activeMood]);

  useEffect(() => {
    let alive = true;
    api
      .health()
      .then((res) => {
        if (!alive || !res?.latest_trade_date) return;
        setHeartbeat({
          latestTradeDate: String(res.latest_trade_date).slice(0, 10),
          tradingDaysCount: Number(res.trading_days_count ?? 0),
          isLive: res.status === "ok",
        });
      })
      .catch(() => {
        // Silent graceful fallback when backend is unreachable
      });
    return () => {
      alive = false;
    };
  }, []);

  const aurora = MOOD_AURORA_STYLE[activeMood];

  return (
    <MotionConfig reducedMotion="user">
      <div data-mood={activeMood} className="min-h-screen w-full bg-app text-ink1">
        <ScrollProgressBeam />

        {/* Section 1: Sticky Minimalist Navbar */}
        <header className="terminal-topbar sticky top-0 z-30 border-b border-hairline">
          <div className="mood-pulse-line pointer-events-none absolute inset-x-0 top-0 h-[1.5px]" />
          <div className="mx-auto flex h-14 max-w-[1160px] items-center justify-between gap-3 px-5 sm:px-8">
            <Link
              href="/"
              title="PGC · 永赚资本"
              className="flex items-center gap-2.5 text-sm font-bold tracking-tight text-ink1"
            >
              <PgcBrandBadge size="md" />
              <span>PGC看盘</span>
              <span className="hidden rounded border border-hairline bg-subtle/80 px-2 py-0.5 text-[10.5px] font-medium text-ink2 sm:inline">
                实战交易纪律工作台
              </span>
            </Link>

            <nav className="hidden items-center gap-6 text-xs font-medium text-ink2 md:flex" aria-label="页面导航">
              <a href="#mood-sandbox" className="transition-colors hover:text-ink1">
                情绪沙盘
              </a>
              <a href="#workflow" className="transition-colors hover:text-ink1">
                交易闭环
              </a>
              <a href="#matrix" className="transition-colors hover:text-ink1">
                核心矩阵
              </a>
              <a href="#us-options" className="transition-colors hover:text-ink1">
                美股拓展
              </a>
            </nav>

            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={toggleOpticTheme}
                title="切换深色 / 浅色看盘主题"
                className="flex h-8 w-8 items-center justify-center rounded-md border border-hairline bg-panel text-ink2 transition-colors hover:border-optic/60 hover:text-ink1"
              >
                {opticTheme === "midnight" ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
              </button>

              <Link
                href="/"
                className="hidden h-8 items-center rounded-md border border-hairline bg-panel px-3 text-xs font-medium text-ink1 transition-colors hover:border-optic/60 hover:text-optic sm:inline-flex"
              >
                游客看盘
              </Link>

              {authUser ? (
                <Link
                  href="/"
                  className="inline-flex h-8 items-center gap-1 rounded-md bg-optic px-3 text-xs font-bold text-slate-950 transition-all hover:brightness-105"
                >
                  <span>进入工作台</span>
                  <ArrowRight className="h-3.5 w-3.5" />
                </Link>
              ) : (
                <Link
                  href="/login"
                  className="inline-flex h-8 items-center gap-1 rounded-md bg-optic px-3 text-xs font-bold text-slate-950 transition-all hover:brightness-105"
                >
                  <span>登录 / 注册</span>
                  <ArrowRight className="h-3.5 w-3.5" />
                </Link>
              )}
            </div>
          </div>
        </header>

        {/* Section 2: Hero + Animated Metrics + Auto-Playing 4-Slice Live Theater */}
        <section className="pgc-optic-grid relative overflow-hidden pb-14 pt-12 sm:pb-20 sm:pt-16">
          <div
            aria-hidden="true"
            className={`pointer-events-none absolute -left-28 -top-8 h-96 w-96 rounded-full blur-3xl transition-colors duration-700 ${aurora.left}`}
          />
          <div
            aria-hidden="true"
            className={`pointer-events-none absolute -right-24 top-12 h-96 w-96 rounded-full blur-3xl transition-colors duration-700 ${aurora.right}`}
          />

          <div className="relative z-10 mx-auto max-w-[1160px] px-5 sm:px-8">
            <motion.div
              initial={{ opacity: 0, y: 16 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ type: "spring", stiffness: 160, damping: 22 }}
              className="mx-auto max-w-[780px] text-center"
            >
              {/* Quiet Online Heartbeat Pill */}
              <div className="inline-flex flex-wrap items-center justify-center gap-2 rounded-full border border-line-strong bg-panel/85 px-3 py-1 text-[11px] text-ink2 shadow-sm">
                <span className="relative flex h-2 w-2 items-center justify-center">
                  <span
                    className={`absolute inline-flex h-full w-full animate-ping rounded-full opacity-60 ${
                      heartbeat?.isLive ? "bg-down" : "bg-optic"
                    }`}
                  />
                  <span
                    className={`relative h-2 w-2 rounded-full ${
                      heartbeat?.isLive ? "bg-down" : "bg-optic"
                    }`}
                  />
                </span>
                {heartbeat ? (
                  <span className="font-mono-num">
                    行情与策略底座在线 · 最新交易日 <b className="text-ink1">{heartbeat.latestTradeDate}</b>
                    {heartbeat.tradingDaysCount > 0 ? ` · 已回溯 ${heartbeat.tradingDaysCount} 交易日` : ""}
                  </span>
                ) : (
                  <span>PGC · 永赚资本 · 专注 A股主线实战与纪律复盘</span>
                )}
              </div>

              <h1 className="mt-5 text-3xl font-extrabold leading-[1.15] tracking-tight text-ink1 sm:text-5xl">
                看懂主线情绪，
                <span className="bg-gradient-to-r from-up via-gold to-up bg-clip-text text-transparent">
                  守住每一次买卖纪律
                </span>
              </h1>

              <p className="mx-auto mt-4 max-w-[660px] text-sm leading-relaxed text-ink2 sm:text-base">
                面向实战交易者的桌面级一体化工作台：把 09:25 集合竞价、多日分批止盈与结构防守、龙虎游资持仓、异动红线和双视角交易参谋收进同一块屏幕，辅以美股期权高阶拓展。
              </p>

              <div className="mt-7 flex flex-wrap items-center justify-center gap-3">
                <Link
                  href="/"
                  className="inline-flex h-11 items-center gap-2 rounded-lg bg-optic px-5 text-sm font-bold text-slate-950 shadow-sm transition-all hover:-translate-y-0.5 hover:brightness-105"
                >
                  <Activity className="h-4 w-4" />
                  <span>进入实盘看盘台</span>
                </Link>
                <Link
                  href={authUser ? "/account" : "/login"}
                  className="inline-flex h-11 items-center gap-2 rounded-lg border border-line-strong bg-panel px-5 text-sm font-semibold text-ink1 transition-all hover:-translate-y-0.5 hover:border-optic/60 hover:text-optic"
                >
                  <ShieldCheck className="h-4 w-4 text-gold" />
                  <span>{authUser ? `个人中心（${authUser.display_name}）` : "账号登录 / 受邀注册"}</span>
                </Link>
              </div>
            </motion.div>

            {/* 4-Metric Precision Animated Strip */}
            <div className="mt-10 grid grid-cols-2 gap-3 lg:grid-cols-4">
              <RevealBlock delay={0.04}>
                <SpotlightCard spotlightTone="optic" className="p-4 text-left">
                  <div className="font-mono-num text-xl font-extrabold text-ink1 sm:text-2xl">
                    <AnimatedMetricValue target={5600} suffix="+" formatter={(n) => n.toLocaleString("en-US")} />
                  </div>
                  <div className="mt-1 text-xs font-semibold text-ink1">全市场 A股实时覆盖</div>
                  <div className="mt-0.5 text-[11px] text-ink2">日周月多周期 + 筹码峰</div>
                </SpotlightCard>
              </RevealBlock>
              <RevealBlock delay={0.08}>
                <SpotlightCard spotlightTone="up" className="p-4 text-left">
                  <div className="font-mono-num text-xl font-extrabold text-ink1 sm:text-2xl">
                    <AnimatedMetricValue target={11} suffix=" 套" />
                  </div>
                  <div className="mt-1 text-xs font-semibold text-ink1">策略赛马与多日防守</div>
                  <div className="mt-0.5 text-[11px] text-ink2">竞价开盘真价回测口径</div>
                </SpotlightCard>
              </RevealBlock>
              <RevealBlock delay={0.12}>
                <SpotlightCard spotlightTone="gold" className="p-4 text-left">
                  <div className="font-mono-num text-xl font-extrabold text-ink1 sm:text-2xl">
                    <AnimatedMetricValue target={60} suffix=" 秒" />
                  </div>
                  <div className="mt-1 text-xs font-semibold text-ink1">盘中量比归一与盯盘</div>
                  <div className="mt-0.5 text-[11px] text-ink2">到价/止损/放量多维提醒</div>
                </SpotlightCard>
              </RevealBlock>
              <RevealBlock delay={0.16}>
                <SpotlightCard spotlightTone="optic" className="p-4 text-left">
                  <div className="font-mono-num text-xl font-extrabold text-ink1 sm:text-2xl">
                    A股 + 美股
                  </div>
                  <div className="mt-1 text-xs font-semibold text-ink1">双市场独立隔离</div>
                  <div className="mt-0.5 text-[11px] text-ink2">A股主战场 · 期权高阶拓展</div>
                </SpotlightCard>
              </RevealBlock>
            </div>

            {/* Auto-Playing Interactive 4-Slice Terminal Showcase */}
            <RevealBlock delay={0.14} className="mt-8">
              <TerminalPreviewSlices
                slices={["auction", "defense", "hotmoney", "advisor"]}
                autoPlay
                instanceId="about-hero"
              />
            </RevealBlock>
          </div>
        </section>

        {/* Interactive Emotion-Cycle Risk Sandbox */}
        <div id="mood-sandbox">
          <EmotionMoodPlayground activeMood={activeMood} onChangeMood={setActiveMood} />
        </div>

        <AboutSections authenticated={Boolean(authUser)} />
      </div>
    </MotionConfig>
  );
}
