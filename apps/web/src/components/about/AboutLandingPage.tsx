"use client";

import { isLightTheme } from "@/lib/themeRegistry";
import { useAppearanceSync } from "@/hooks/useAppearanceSync";
import { useEffect, useState } from "react";
import Link from "next/link";
import { MotionConfig } from "motion/react";
import { Activity, ArrowRight, Moon, Sun } from "lucide-react";
import { PgcBrandMark } from "@/components/shared/PgcBrandMark";
import { TerminalPreviewSlices } from "@/components/showcase/TerminalPreviewSlices";
import { api } from "@/lib/api";
import { ApiError } from "@/lib/httpClient";
import {
  applyRestoredAuth,
  hasSessionHint,
  setSessionHint,
  useAuthStore,
  useTerminalStore,
} from "@/stores/useTerminalStore";
import { AnimatedMetricValue, ScrollProgressBeam } from "./AboutMotionPrimitives";
import { AboutSections } from "./AboutSections";
import { EmotionMoodPlayground, type MoodStageKey } from "./EmotionMoodPlayground";

const navigation = [
  ["showcase", "实景剧场"],
  ["mood-sandbox", "情绪闸门"],
  ["workbenches", "六大工作台"],
  ["workflow", "交易闭环"],
  ["matrix", "核心系统"],
];

function TelemetryStrip() {
  const metrics = [
    [<AnimatedMetricValue key="symbols" target={5600} formatter={(n) => n.toLocaleString("en-US")} suffix="+" />,
      "全 A 股多周期看盘", "多图联看、动态可见区间筹码峰、神奇九转与缠论结构"],
    [<AnimatedMetricValue key="workbenches" target={6} suffix=" 大" />,
      "零重叠核心工作台", "实盘看盘、市场全景、选股策略、情报室、复盘与账本"],
    [<AnimatedMetricValue key="strategies" target={6} suffix=" 套" />,
      "实证策略与双轨验真", "样本外盲测进化，覆盖 56 个细分题材早发现潜伏"],
    ["四幕闭环", "交易日活体时间轨", "08:45 早盘 · 09:30 盘中 · 选股与 AI · 15:00 盘后"],
  ] as const;

  return (
    <dl className="grid grid-cols-2 divide-x divide-hairline overflow-hidden rounded-md border border-hairline bg-panel lg:grid-cols-4">
      {metrics.map(([value, label, detail], i) => (
        <div key={label} className={`flex flex-col p-3 sm:p-5 ${i >= 2 ? "border-t border-hairline lg:border-t-0" : ""}`}>
          <dt className="text-xs font-semibold sm:text-sm">{label}</dt>
          <dd className="font-mono-num order-first mb-1.5 text-xl font-bold tabular-nums sm:text-2xl">{value}</dd>
          <dd className="mt-1 text-[11px] leading-relaxed text-ink2 sm:text-xs">{detail}</dd>
        </div>
      ))}
    </dl>
  );
}

export function AboutLandingPage() {
  const opticTheme = useAppearanceSync();
  const toggleOpticTheme = useTerminalStore((s) => s.toggleOpticTheme);
  const authUser = useAuthStore((s) => s.authUser);
  const accessToken = useAuthStore((s) => s.accessToken);

  const [latest, setLatest] = useState<string | null>(null);
  const [activeMood, setActiveMood] = useState<MoodStageKey>("start");

  // Hydrate authenticated session silently when opening /about in a fresh tab
  useEffect(() => {
    if (accessToken || !hasSessionHint()) return;
    let alive = true;
    const capturedGen = useAuthStore.getState().generation;
    api
      .refreshSession()
      .then((res) => {
        if (alive && res.access_token) {
          applyRestoredAuth(res.user, res.access_token, capturedGen);
        }
      })
      .catch((err) => {
        if (
          alive &&
          !(err instanceof ApiError && err.status === 409) &&
          capturedGen === useAuthStore.getState().generation
        ) {
          setSessionHint(false);
        }
      });
    return () => {
      alive = false;
    };
  }, [accessToken]);

  useEffect(() => {
    setLatest(null);
    if (!accessToken) return;
    let active = true;
    api.health().then((res) => {
      if (active && res.status === "ok" && res.latest_trade_date) {
        setLatest(String(res.latest_trade_date).slice(0, 10));
      }
    }).catch(() => { /* Leave the neutral brand label until health is confirmed. */ });
    return () => { active = false; };
  }, [accessToken]);

  return (
    <MotionConfig reducedMotion="user">
      <div data-mood={activeMood} className="min-h-screen bg-app text-ink1">
        <ScrollProgressBeam />
        <header className="sticky top-0 z-30 border-b border-hairline bg-rail">
          <div className="mx-auto flex h-12 max-w-[1280px] items-center justify-between gap-3 px-4 sm:px-8">
            <Link href="/" className="flex items-center gap-2 text-base font-extrabold tracking-tight">
              <PgcBrandMark size={26} />PGC
            </Link>
            <nav aria-label="产品介绍" className="hidden divide-x divide-hairline text-xs text-ink2 md:flex">
              {navigation.map(([id, label]) => (
                <a key={id} href={`#${id}`} className="px-3 hover:text-ink1 lg:px-5">{label}</a>
              ))}
            </nav>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={toggleOpticTheme}
                aria-label="切换深色与明亮主题"
                className="grid h-8 w-8 place-items-center rounded border border-hairline hover:border-line-strong"
              >
                {!isLightTheme(opticTheme) ? <Sun size={15} /> : <Moon size={15} />}
              </button>
              {authUser ? (
                <Link
                  href="/"
                  className="inline-flex h-8 items-center gap-1 rounded bg-optic px-3 text-xs font-bold text-[var(--control-ink)]"
                >
                  进入工作台 <ArrowRight size={14} />
                </Link>
              ) : (
                <>
                  <Link
                    href="/login"
                    className="inline-flex h-8 items-center rounded border border-hairline px-3 text-xs font-semibold text-ink1 hover:border-line-strong hover:bg-subtle"
                  >
                    登录
                  </Link>
                  <Link
                    href="/register"
                    className="inline-flex h-8 items-center gap-1 rounded bg-optic px-3 text-xs font-bold text-[var(--control-ink)]"
                  >
                    注册体验 <ArrowRight size={14} />
                  </Link>
                </>
              )}
            </div>
          </div>
        </header>
        <main>
          <section id="showcase" className="pgc-optic-grid scroll-mt-12 border-b border-hairline">
            <div className="mx-auto max-w-[1280px] px-4 py-9 sm:px-8 lg:py-14">
              <div className="mb-8 grid items-center gap-8 lg:mb-12 lg:grid-cols-[0.85fr_1.15fr] xl:gap-14">
                <div>
                  <div className="inline-flex items-center gap-2 rounded-full border border-hairline bg-panel px-3 py-1.5 text-[11px] text-ink2">
                    <Activity size={14} className="text-gold motion-safe:animate-pulse" />
                    {authUser && latest ? (
                      <span>A 股行情与策略底座在线 · <time>{latest}</time></span>
                    ) : "PGC · A 股专业实战交易工作台"}
                  </div>
                  <h1 className="mb-5 mt-6 text-[clamp(2rem,3.6vw,3.5rem)] font-extrabold leading-[1.24] tracking-tight">
                    开盘前选好标的，<br />出手前量好风险。
                  </h1>
                  <p className="text-sm leading-7 text-ink2 xl:text-base xl:leading-8">
                    面向 A 股实战交易者的六大零重叠工作台：09:25 竞价定格、
                    <br className="hidden sm:inline" />
                    主图三色战术带算仓、AI 情报多空会诊到盘后逐笔归因。
                  </p>
                  <div className="mt-7 flex flex-wrap items-center gap-4 text-sm">
                    <Link href="/" className="inline-flex items-center gap-2 rounded bg-optic px-4 py-2.5 font-bold text-[var(--control-ink)]">
                      进入实盘工作台 <ArrowRight size={15} />
                    </Link>
                    {!authUser && (
                      <Link href="/register" className="rounded border border-line-strong px-4 py-2.5 font-semibold hover:bg-subtle">
                        注册账号
                      </Link>
                    )}
                    <a href="#mood-sandbox" className="border-b border-line-strong pb-0.5 hover:border-optic">试试情绪闸门</a>
                  </div>
                </div>
                <div className="min-w-0">
                  <TerminalPreviewSlices slices={["auction", "defense", "advisor", "hotmoney"]} autoPlay instanceId="about-hero" />
                </div>
              </div>
              <TelemetryStrip />
            </div>
          </section>
          <div className="mx-auto max-w-[1280px] px-4 sm:px-8">
            <EmotionMoodPlayground activeMood={activeMood} onChangeMood={setActiveMood} />
            <AboutSections authenticated={Boolean(authUser)} />
          </div>
        </main>
      </div>
    </MotionConfig>
  );
}
