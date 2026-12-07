"use client";

import Link from "next/link";
import { BellRing, Sparkles, TrendingUp } from "lucide-react";
import { PgcBrandBadge } from "@/components/shared/PgcBrandMark";

export interface PasswordStrength {
  score: 0 | 1 | 2 | 3 | 4;
  label: string;
  barClass: string;
  textClass: string;
  hint: string;
}

export function evaluatePasswordStrength(pwd: string): PasswordStrength {
  if (!pwd) {
    return {
      score: 0,
      label: "",
      barClass: "bg-subtle",
      textClass: "text-ink2",
      hint: "至少 6 位，建议字母+数字组合",
    };
  }
  let pts = 0;
  if (pwd.length >= 6) pts += 1;
  if (pwd.length >= 10) pts += 1;
  if (/[a-z]/.test(pwd) && /[A-Z]/.test(pwd)) pts += 1;
  else if (/[a-zA-Z]/.test(pwd) && /\d/.test(pwd)) pts += 1;
  if (/[^a-zA-Z0-9]/.test(pwd) || (/[a-z]/.test(pwd) && /[A-Z]/.test(pwd) && /\d/.test(pwd))) {
    pts += 1;
  }

  const clamped = Math.max(1, Math.min(4, pwd.length < 6 ? 1 : pts)) as 1 | 2 | 3 | 4;
  if (clamped === 1) {
    return {
      score: 1,
      label: "偏弱",
      barClass: "bg-up",
      textClass: "text-up",
      hint: "长度至少 6 位，可加入数字提升安全性",
    };
  }
  if (clamped === 2) {
    return {
      score: 2,
      label: "中等",
      barClass: "bg-gold",
      textClass: "text-gold",
      hint: "不错，加入大小写字母或符号会更安全",
    };
  }
  if (clamped === 3) {
    return {
      score: 3,
      label: "较强",
      barClass: "bg-optic",
      textClass: "text-optic",
      hint: "安全性良好，适合实盘账户使用",
    };
  }
  return {
    score: 4,
    label: "极强",
    barClass: "bg-down",
    textClass: "text-down",
    hint: "高强度密码，账户防护稳妥",
  };
}

/** Realistic A-Share Candlestick Showcase SVG: First-Board Breakout -> Shrinking Pullback to MA5 -> Wave 2 Surge. */
export function KlineAtmosphereShowcase() {
  const candles: Array<{
    x: number;
    o: number;
    c: number;
    h: number;
    l: number;
    vol: number;
    tag?: string;
  }> = [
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

  const ma5Points =
    "26,158 50,157 74,154 98,153 122,147 146,129 170,122 194,121 218,120 242,113 266,102 290,91 314,84 338,75 362,61";
  const ma10Points =
    "26,164 50,162 74,160 98,158 122,155 146,144 170,136 194,132 218,129 242,124 266,116 290,108 314,101 338,93 362,82";

  return (
    <div className="relative overflow-hidden rounded-xl border border-hairline bg-panel/90 p-4 shadow-2xl backdrop-blur-sm">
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

      <svg
        viewBox="0 0 392 225"
        className="h-[195px] w-full select-none"
        role="img"
        aria-label="红涨绿跌K线与均价线走势示意"
      >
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

        <polygon points={`26,174 ${ma5Points} 362,174`} fill="url(#pgcAreaGlow)" />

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

        {candles.map((k, idx) => {
          const isUp = k.c <= k.o;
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

        <g>
          <rect
            x="108"
            y="83"
            width="66"
            height="17"
            rx="4"
            fill="rgb(var(--up-rgb))"
            fillOpacity="0.18"
          />
          <text x="141" y="95" textAnchor="middle" fill="rgb(var(--up-rgb))" fontSize="9.5" fontWeight="700">
            早盘硬首板
          </text>
        </g>
        <g>
          <rect
            x="181"
            y="134"
            width="76"
            height="17"
            rx="4"
            fill="rgb(var(--gold-rgb))"
            fillOpacity="0.2"
          />
          <text x="219" y="146" textAnchor="middle" fill="rgb(var(--gold-rgb))" fontSize="9.5" fontWeight="700">
            缩量回踩低吸
          </text>
        </g>
      </svg>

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

export function AuthHeroColumn() {
  return (
    <section className="relative hidden flex-col justify-between overflow-hidden border-r border-hairline bg-rail p-8 lg:flex lg:w-[55%] xl:p-12">
      <div
        aria-hidden="true"
        className="pointer-events-none absolute -left-24 -top-24 h-80 w-80 rounded-full bg-optic/10 blur-3xl"
      />
      <div
        aria-hidden="true"
        className="pointer-events-none absolute -bottom-24 right-8 h-80 w-80 rounded-full bg-up/10 blur-3xl"
      />

      <div className="relative z-10 flex items-center justify-between">
        <Link
          href="/"
          title="PGC · 永赚资本"
          className="flex items-center gap-2.5 text-base font-bold tracking-tight text-ink1"
        >
          <PgcBrandBadge size="lg" />
          <span>PGC看盘</span>
          <span className="rounded border border-hairline bg-subtle px-2 py-0.5 text-[11px] font-medium text-ink2">
            A股实盘看盘与AI副驾驶
          </span>
        </Link>
      </div>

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

      <div className="relative z-10 flex items-center justify-between text-[11px] text-ink2">
        <span>红涨绿跌 · 专注 A 股实战看盘体验</span>
        <span className="font-mono-num">5,660+ A股实盘行情就绪</span>
      </div>
    </section>
  );
}
