"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { ArrowRight, Activity, Moon, ShieldCheck, Sun } from "lucide-react";
import { PgcBrandBadge } from "@/components/shared/PgcBrandMark";
import { TerminalPreviewSlices } from "@/components/showcase/TerminalPreviewSlices";
import { api } from "@/lib/api";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { AboutSections } from "./AboutSections";

interface LiveHeartbeat {
  latestTradeDate: string;
  tradingDaysCount: number;
  isLive: boolean;
}

const HERO_METRICS = [
  { value: "5,600+", label: "全市场 A股实时覆盖", note: "日周月多周期 + 筹码峰" },
  { value: "11 套", label: "策略赛马与多日防守", note: "竞价开盘真价回测口径" },
  { value: "60 秒", label: "盘中量比归一与盯盘", note: "到价/止损/放量多维提醒" },
  { value: "A股 + 美股", label: "双市场独立隔离", note: "A股主战场 · 期权高阶拓展" },
] as const;

export function AboutLandingPage() {
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const toggleOpticTheme = useTerminalStore((s) => s.toggleOpticTheme);
  const colorScheme = useTerminalStore((s) => s.colorScheme);
  const authUser = useAuthStore((s) => s.authUser);

  const [heartbeat, setHeartbeat] = useState<LiveHeartbeat | null>(null);

  useEffect(() => {
    const root = document.documentElement;
    root.setAttribute("data-optic", opticTheme);
    root.setAttribute("data-color-scheme", colorScheme);
  }, [opticTheme, colorScheme]);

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

  return (
    <div className="min-h-screen w-full bg-app text-ink1">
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

      {/* Section 2: Hero + Interactive 4-Slice Terminal Preview */}
      <section className="pgc-optic-grid relative overflow-hidden pb-14 pt-12 sm:pb-20 sm:pt-16">
        <div
          aria-hidden="true"
          className="pointer-events-none absolute -left-32 top-0 h-96 w-96 rounded-full bg-optic/10 blur-3xl"
        />
        <div
          aria-hidden="true"
          className="pointer-events-none absolute -right-24 top-12 h-96 w-96 rounded-full bg-up/10 blur-3xl"
        />

        <div className="relative z-10 mx-auto max-w-[1160px] px-5 sm:px-8">
          <div className="mx-auto max-w-[780px] text-center">
            {/* Quiet Online Heartbeat Pill */}
            <div className="inline-flex flex-wrap items-center justify-center gap-2 rounded-full border border-line-strong bg-panel/85 px-3 py-1 text-[11px] text-ink2 shadow-sm">
              <span className={`h-2 w-2 rounded-full ${heartbeat?.isLive ? "bg-down" : "bg-optic"}`} />
              {heartbeat ? (
                <span className="font-mono-num">
                  行情与策略底座在线 · 最新交易日 <b className="text-ink1">{heartbeat.latestTradeDate}</b>
                  {heartbeat.tradingDaysCount > 0 ? ` · 已回溯 ${heartbeat.tradingDaysCount} 交易日` : ""}
                </span>
              ) : (
                <span>PGC · 永赚资本 · 专注 A股主线实战与纪律复盘</span>
              )}
            </div>

            <h1 className="mt-5 text-3xl font-extrabold leading-[1.16] tracking-tight text-ink1 sm:text-5xl">
              看懂主线情绪，
              <span className="text-up">守住每一次买卖纪律</span>
            </h1>

            <p className="mx-auto mt-4 max-w-[660px] text-sm leading-relaxed text-ink2 sm:text-base">
              面向实战交易者的桌面级一体化工作台：把 09:25 集合竞价、多日分批止盈与结构防守、龙虎游资持仓、异动红线和双视角交易参谋收进同一块屏幕，辅以美股期权高阶拓展。
            </p>

            <div className="mt-7 flex flex-wrap items-center justify-center gap-3">
              <Link
                href="/"
                className="inline-flex h-11 items-center gap-2 rounded-lg bg-optic px-5 text-sm font-bold text-slate-950 shadow-sm transition-all hover:brightness-105"
              >
                <Activity className="h-4 w-4" />
                <span>进入实盘看盘台</span>
              </Link>
              <Link
                href={authUser ? "/account" : "/login"}
                className="inline-flex h-11 items-center gap-2 rounded-lg border border-line-strong bg-panel px-5 text-sm font-semibold text-ink1 transition-colors hover:border-optic/60 hover:text-optic"
              >
                <ShieldCheck className="h-4 w-4 text-gold" />
                <span>{authUser ? `个人中心（${authUser.display_name}）` : "账号登录 / 受邀注册"}</span>
              </Link>
            </div>
          </div>

          {/* 4-Metric Precision Strip */}
          <div className="mt-10 grid grid-cols-2 gap-3 lg:grid-cols-4">
            {HERO_METRICS.map((m) => (
              <div key={m.label} className="panel-card p-4 text-left">
                <div className="font-mono-num text-xl font-extrabold text-ink1 sm:text-2xl">
                  {m.value}
                </div>
                <div className="mt-1 text-xs font-semibold text-ink1">{m.label}</div>
                <div className="mt-0.5 text-[11px] text-ink2">{m.note}</div>
              </div>
            ))}
          </div>

          {/* Interactive 4-Slice Terminal Showcase */}
          <div className="mt-8">
            <TerminalPreviewSlices slices={["auction", "defense", "hotmoney", "advisor"]} />
          </div>
        </div>
      </section>

      <AboutSections authenticated={Boolean(authUser)} />
    </div>
  );
}
