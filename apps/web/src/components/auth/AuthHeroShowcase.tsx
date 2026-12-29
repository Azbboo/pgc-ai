"use client";

import type { MouseEvent } from "react";
import Link from "next/link";
import { m, MotionConfig, useMotionValue } from "motion/react";
import { useFinePointer, useMotionGuard } from "@/lib/useMotionGuard";
import styles from "./AuthHeroShowcase.module.css";
import { ArrowUpRight } from "lucide-react";
import { PgcBrandMark } from "@/components/shared/PgcBrandMark";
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
      barClass: "bg-statusDanger",
      textClass: "text-statusDanger",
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
      hint: "可以再增加密码长度",
    };
  }
  return {
    score: 4,
    label: "极强",
    barClass: "bg-statusSuccess",
    textClass: "text-statusSuccess",
    hint: "请避免与其他账户共用密码",
  };
}

export function AuthHeroColumn({ formFocused }: { formFocused: boolean }) {
  const finePointer = useFinePointer();
  const { motionPaused } = useMotionGuard();
  const glowX = useMotionValue(-360);
  const glowY = useMotionValue(-360);
  const interactive = finePointer && !motionPaused && !formFocused;

  const onMove = (e: MouseEvent<HTMLElement>) => {
    if (!interactive) return;
    const rect = e.currentTarget.getBoundingClientRect();
    glowX.set(e.clientX - rect.left);
    glowY.set(e.clientY - rect.top);
  };

  const onLeave = () => {
    glowX.set(-360);
    glowY.set(-360);
  };

  return (
    <section
      onMouseMove={onMove}
      onMouseLeave={onLeave}
      className="group relative hidden w-[56%] flex-col justify-between overflow-hidden border-r border-hairline bg-rail px-8 py-7 lg:flex xl:px-12 xl:py-9"
    >
      <div
        aria-hidden="true"
        className="pgc-optic-grid pointer-events-none absolute inset-0 [mask-image:radial-gradient(ellipse,#000_20%,transparent_75%)]"
      />
      <m.div
        aria-hidden="true"
        style={{
          x: glowX,
          y: glowY,
          background: "radial-gradient(circle, rgb(var(--optic-rgb) / 0.13) 0%, transparent 70%)",
        }}
        className={`pointer-events-none absolute -left-[260px] -top-[260px] h-[520px] w-[520px] rounded-full transition-opacity duration-300 motion-reduce:hidden ${
          interactive ? "opacity-0 group-hover:opacity-100" : "opacity-0"
        }`}
      />
      <div className="relative flex items-center justify-between">
        <Link href="/" className="flex items-center gap-1 text-lg font-extrabold tracking-tight">
          <PgcBrandMark size={34} />
          PGC 看盘
        </Link>
        <Link href="/about" className="inline-flex items-center gap-1 text-[13px] text-ink2 hover:text-optic">
          了解产品
          <ArrowUpRight size={15} />
        </Link>
      </div>

      <div className="relative mx-auto my-9 w-full max-w-[640px]">
        <h2 className="text-[30px] font-bold tracking-tight xl:text-[36px]">
          从竞价选股到盘后复盘
        </h2>
        <p className="mb-7 mt-2 text-sm leading-relaxed text-ink2">
          看竞价承接，在图上量好风险，再把成交与原计划逐笔核对。
        </p>
        <MotionConfig reducedMotion="user">
          <div className={`transition-opacity duration-300 motion-reduce:transition-none ${formFocused ? `opacity-80 ${styles.dimmed}` : ""}`}>
            <TerminalPreviewSlices
              slices={["auction", "defense", "advisor"]}
              compact
              autoPlay={!formFocused}
              instanceId="auth-hero"
            />
          </div>
        </MotionConfig>
        <p role="status" className="mt-2 h-4 text-right text-xs text-ink2">
          {formFocused ? "输入中 · 已暂停轮播" : ""}
        </p>
      </div>
      <p className="relative text-xs text-ink2">示例仅用于展示看盘功能，不构成投资建议。</p>
    </section>
  );
}
