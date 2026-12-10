"use client";

import Link from "next/link";
import { ArrowUpRight, Flame, Scale, ShieldCheck } from "lucide-react";
import { PgcBrandBadge } from "@/components/shared/PgcBrandMark";
import { TerminalPreviewSlices } from "@/components/showcase/TerminalPreviewSlices";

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

const AUTH_PILLARS = [
  {
    icon: Flame,
    tone: "text-up",
    title: "09:25 竞价与策略赛马",
    desc: "开盘真价回测、封单变化追踪与 11 套可进化短线策略",
  },
  {
    icon: ShieldCheck,
    tone: "text-gold",
    title: "分批止盈与结构防守",
    desc: "三重趋势门控筛查买点，收盘结构止损防盘中假洗出",
  },
  {
    icon: Scale,
    tone: "text-optic",
    title: "参谋双视角与错题账本",
    desc: "多空对辩给出触发与失效价，人工调参审批后落盘",
  },
] as const;

export function AuthHeroColumn() {
  return (
    <section className="pgc-optic-grid relative hidden flex-col justify-between overflow-hidden border-r border-hairline bg-rail p-8 lg:flex lg:w-[58%] xl:p-11">
      <div className="mood-pulse-line pointer-events-none absolute inset-x-0 top-0 h-[1.5px]" />
      <div
        aria-hidden="true"
        className="pointer-events-none absolute -left-24 -top-24 h-80 w-80 rounded-full bg-optic/10 blur-3xl"
      />
      <div
        aria-hidden="true"
        className="pointer-events-none absolute -bottom-28 right-6 h-80 w-80 rounded-full bg-up/10 blur-3xl"
      />

      {/* Top Brand Header + /about Link */}
      <div className="relative z-10 flex items-center justify-between gap-3">
        <Link
          href="/"
          title="PGC · 永赚资本"
          className="flex items-center gap-2.5 text-base font-bold tracking-tight text-ink1 transition-opacity hover:opacity-90"
        >
          <PgcBrandBadge size="lg" />
          <span>PGC看盘</span>
          <span className="rounded border border-hairline bg-panel/85 px-2 py-0.5 text-[11px] font-medium text-ink2">
            A股实战工作台 · 美股期权拓展
          </span>
        </Link>

        <Link
          href="/about"
          className="inline-flex items-center gap-1 rounded-full border border-line-strong bg-panel/80 px-3 py-1 text-[11px] font-semibold text-ink1 transition-colors hover:border-optic/60 hover:text-optic"
        >
          <span>了解完整能力</span>
          <ArrowUpRight className="h-3.5 w-3.5" />
        </Link>
      </div>

      {/* Center Editorial Headline + Interactive 3-Slice Terminal Preview */}
      <div className="relative z-10 mx-auto my-6 w-full max-w-[650px] space-y-5">
        <div className="space-y-2.5">
          <div className="inline-flex items-center gap-2 rounded-full border border-hairline bg-panel/75 px-2.5 py-1 text-[11px] text-ink2">
            <span className="h-1.5 w-1.5 rounded-full bg-up" />
            <span>从 08:45 盘前定调到 15:25 复盘进化的一体化交易纪律工作台</span>
          </div>
          <h1 className="text-3xl font-extrabold leading-[1.18] tracking-tight text-ink1 xl:text-[36px]">
            看懂主线情绪，
            <span className="text-up">守住每一次买卖纪律</span>
          </h1>
          <p className="max-w-[580px] text-[13px] leading-relaxed text-ink2">
            把全市场行情、09:25 集合竞价、龙虎游资持仓、异动红线与交易参谋收进同一块屏幕——不追情绪噪音，每笔计划都有触发价、止损线与盘后验真。
          </p>
        </div>

        <TerminalPreviewSlices
          slices={["auction", "defense", "advisor"]}
          compact
          autoPlay={false}
          instanceId="auth-hero"
        />

        <div className="grid grid-cols-3 gap-2.5">
          {AUTH_PILLARS.map((item) => {
            const Icon = item.icon;
            return (
              <div
                key={item.title}
                className="rounded-lg border border-hairline bg-panel/75 p-3 backdrop-blur-sm"
              >
                <Icon className={`mb-1.5 h-4 w-4 ${item.tone}`} />
                <div className="text-xs font-bold text-ink1">{item.title}</div>
                <p className="mt-1 text-[11px] leading-snug text-ink2">{item.desc}</p>
              </div>
            );
          })}
        </div>
      </div>

      {/* Bottom Restrained Footer */}
      <div className="relative z-10 flex items-center justify-between border-t border-hairline/70 pt-3 text-[11px] text-ink2">
        <span>PGC · 永赚资本 · 量化纪律辅助终端，不构成投资建议</span>
        <span className="font-mono-num">5,600+ A股 · 11 套策略 · 美股期权</span>
      </div>
    </section>
  );
}
