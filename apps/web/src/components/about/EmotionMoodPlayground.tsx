"use client";

import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import { Flame, ShieldAlert, ShieldCheck, Snowflake, Sparkles, TrendingUp } from "lucide-react";
import { RevealBlock, SpotlightCard } from "./AboutMotionPrimitives";

export type MoodStageKey = "ice" | "start" | "ferment" | "climax" | "ebb";

interface MoodProfile {
  key: MoodStageKey;
  label: string;
  tempRange: string;
  capPct: number;
  allowNewBuy: boolean;
  toneText: string;
  toneBar: string;
  toneBadge: string;
  headline: string;
  focusStrategies: string[];
  disciplineNote: string;
  forbiddenAction: string;
  icon: typeof Flame;
}

export const MOOD_PROFILES: readonly MoodProfile[] = [
  {
    key: "ice",
    label: "冰点期",
    tempRange: "情绪温度 15–32",
    capPct: 10,
    allowNewBuy: true,
    toneText: "text-optic",
    toneBar: "bg-optic",
    toneBadge: "border-optic/45 bg-optic/15 text-optic",
    headline: "极度缩量试错 · 轻仓盯首板活口",
    focusStrategies: ["极轻仓观察活口", "早盘先手硬首板"],
    disciplineNote: "大盘刚历普跌释放，仅允许 ≤10% 仓位试错最具辨识度的新题材活口，绝不重仓抄底旧主线。",
    forbiddenAction: "严禁中位股补跌接飞刀",
    icon: Snowflake,
  },
  {
    key: "start",
    label: "启动期",
    tempRange: "情绪温度 46–64",
    capPct: 50,
    allowNewBuy: true,
    toneText: "text-gold",
    toneBar: "bg-gold",
    toneBadge: "border-gold/45 bg-gold/15 text-gold",
    headline: "主线破冰共振 · 竞价弱转强与前排进攻",
    focusStrategies: ["主线分歧弱转强", "09:25 竞价猎手", "今日首板精选"],
    disciplineNote: "板块涨停梯队形成、赚钱效应回暖，围绕主线前排温和红开分批低吸，单票严控 20% 内并配结构止损。",
    forbiddenAction: "拒绝尾盘无助攻杂毛偷袭",
    icon: Sparkles,
  },
  {
    key: "ferment",
    label: "发酵主升",
    tempRange: "情绪温度 65–81",
    capPct: 70,
    allowNewBuy: true,
    toneText: "text-up",
    toneBar: "bg-up",
    toneBadge: "border-up/45 bg-up/15 text-up",
    headline: "主线全面加速 · 趋势中军与分批锁利并进",
    focusStrategies: ["主线中军趋势回踩", "连板龙头接力", "温和放量启动"],
    disciplineNote: "黄金出击窗口，允许总仓抬升至 70%，持仓触达 +8%~+10% 果断分批止盈锁半仓、余仓上移保本博弈主升。",
    forbiddenAction: "切忌脱离 5 日线盲目追高乖离股",
    icon: Flame,
  },
  {
    key: "climax",
    label: "高潮一致",
    tempRange: "情绪温度 82–96",
    capPct: 45,
    allowNewBuy: true,
    toneText: "text-purpleWarn",
    toneBar: "bg-purpleWarn",
    toneBadge: "border-purpleWarn/45 bg-purpleWarn/15 text-purpleWarn",
    headline: "情绪一致过热 · 逢高分批兑现、严防次日强分歧",
    focusStrategies: ["持仓分批止盈兑现", "仅盯核心分歧承接"],
    disciplineNote: "全市场一致性过高时盈亏比迅速走低，主动收缩总仓至 45% 以下，优先锁定既有浮盈并核查十日异动红线。",
    forbiddenAction: "禁止高位一致顶一字与后排跟风接力",
    icon: TrendingUp,
  },
  {
    key: "ebb",
    label: "退潮防守",
    tempRange: "亏钱效应蔓延",
    capPct: 0,
    allowNewBuy: false,
    toneText: "text-down",
    toneBar: "bg-down",
    toneBadge: "border-down/45 bg-down/15 text-down",
    headline: "自动空仓保护 · 管住手就是最高胜率",
    focusStrategies: ["全主战策略自动屏蔽", "盘后错题归因复盘"],
    disciplineNote: "跌停家数放大或炸板潮触发底层风控闸门，自动将进攻总仓压降至 0%，阻断情绪化回本交易导致的连环大面。",
    forbiddenAction: "禁止一切新开进攻买点提案",
    icon: ShieldAlert,
  },
];

export interface EmotionMoodPlaygroundProps {
  activeMood: MoodStageKey;
  onChangeMood: (next: MoodStageKey) => void;
}

export function EmotionMoodPlayground({
  activeMood,
  onChangeMood,
}: EmotionMoodPlaygroundProps) {
  const reduced = useReducedMotion();
  const profile = MOOD_PROFILES.find((m) => m.key === activeMood) ?? MOOD_PROFILES[1]!;
  const ActiveIcon = profile.icon;

  return (
    <section className="border-t border-hairline py-12 sm:py-16">
      <div className="mx-auto max-w-[1160px] px-5 sm:px-8">
        <RevealBlock>
          <SpotlightCard spotlightTone="mood" className="p-5 sm:p-7">
            <div className="flex flex-col justify-between gap-4 border-b border-hairline pb-5 lg:flex-row lg:items-end">
              <div className="max-w-[560px]">
                <div className="inline-flex items-center gap-1.5 text-[11px] font-semibold tracking-wider text-gold">
                  <Sparkles className="h-3.5 w-3.5" />
                  <span>互动体验 · 试试拨动市场情绪周期</span>
                </div>
                <h2 className="mt-1.5 text-xl font-extrabold tracking-tight text-ink1 sm:text-2xl">
                  同一只股票，在不同情绪周期下应有完全不同的仓位纪律
                </h2>
                <p className="mt-1 text-xs leading-relaxed text-ink2">
                  点击下方 5 档情绪阶段，实时感受整页氛围极光、硬风控仓位上限与策略闸门的联动切换。
                </p>
              </div>

              {/* Interactive 5-Stage Mood Selector */}
              <div
                role="tablist"
                aria-label="情绪周期风控沙盘切换"
                className="flex flex-wrap items-center gap-1 rounded-xl border border-hairline bg-subtle/80 p-1"
              >
                {MOOD_PROFILES.map((item) => {
                  const isActive = item.key === activeMood;
                  const Icon = item.icon;
                  return (
                    <button
                      key={item.key}
                      type="button"
                      role="tab"
                      aria-selected={isActive}
                      onClick={() => onChangeMood(item.key)}
                      className={`relative inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-semibold transition-colors ${
                        isActive ? "text-ink1" : "text-ink2 hover:text-ink1"
                      }`}
                    >
                      {isActive && (
                        <motion.span
                          layoutId="mood-sandbox-pill"
                          transition={{ type: "spring", stiffness: 360, damping: 28 }}
                          className="absolute inset-0 rounded-lg border border-line-strong bg-panel shadow-sm"
                        />
                      )}
                      <Icon className={`relative z-10 h-3.5 w-3.5 ${isActive ? item.toneText : "text-ink2"}`} />
                      <span className="relative z-10">{item.label}</span>
                    </button>
                  );
                })}
              </div>
            </div>

            {/* Live Reactive Risk Gauge + Rules Output */}
            <div className="mt-5 grid grid-cols-1 gap-5 lg:grid-cols-[0.95fr_1.45fr]">
              {/* Left: Animated Position Cap Gauge */}
              <div className="flex flex-col justify-between rounded-xl border border-hairline bg-rail/80 p-4 sm:p-5">
                <div className="flex items-center justify-between gap-2">
                  <span className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-bold ${profile.toneBadge}`}>
                    <ActiveIcon className="h-3.5 w-3.5" />
                    {profile.label}
                  </span>
                  <span className="font-mono-num text-[11px] text-ink2">{profile.tempRange}</span>
                </div>

                <div className="my-4">
                  <div className="text-xs text-ink2">建议硬风控总仓上限</div>
                  <div className="mt-1 flex items-baseline gap-2">
                    <motion.span
                      key={profile.capPct}
                      initial={reduced ? false : { opacity: 0, y: 8 }}
                      animate={{ opacity: 1, y: 0 }}
                      className={`font-mono-num text-4xl font-extrabold tracking-tight ${profile.toneText}`}
                    >
                      {profile.capPct}%
                    </motion.span>
                    <span className="text-xs text-ink2">
                      {profile.allowNewBuy ? "允许择机出手" : "强制防守空仓"}
                    </span>
                  </div>
                  <div className="mt-3 h-2 w-full overflow-hidden rounded-full bg-subtle">
                    <motion.div
                      animate={{ width: `${profile.capPct}%` }}
                      transition={{ type: "spring", stiffness: 150, damping: 22 }}
                      className={`h-full rounded-full ${profile.toneBar}`}
                    />
                  </div>
                </div>

                <div
                  className={`flex items-center gap-2 rounded-lg border px-3 py-2 text-[11px] font-semibold ${
                    profile.allowNewBuy
                      ? "border-hairline bg-panel/80 text-ink1"
                      : "border-up/50 bg-up/10 text-up"
                  }`}
                >
                  {profile.allowNewBuy ? (
                    <ShieldCheck className="h-4 w-4 shrink-0 text-optic" />
                  ) : (
                    <ShieldAlert className="h-4 w-4 shrink-0 text-up" />
                  )}
                  <span>{profile.headline}</span>
                </div>
              </div>

              {/* Right: Animated Strategy & Discipline Card */}
              <AnimatePresence mode="wait">
                <motion.div
                  key={profile.key}
                  initial={reduced ? false : { opacity: 0, y: 8 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={reduced ? undefined : { opacity: 0, y: -6 }}
                  transition={{ duration: 0.18 }}
                  className="grid grid-cols-1 gap-3 sm:grid-cols-2"
                >
                  <div className="rounded-xl border border-hairline bg-subtle/40 p-4">
                    <div className="text-[11px] font-semibold text-ink2">当前主推策略与动作</div>
                    <div className="mt-2.5 flex flex-wrap gap-1.5">
                      {profile.focusStrategies.map((st) => (
                        <span
                          key={st}
                          className="rounded-md border border-hairline bg-panel px-2.5 py-1 text-xs font-semibold text-ink1"
                        >
                          {st}
                        </span>
                      ))}
                    </div>
                  </div>

                  <div className="rounded-xl border border-up/30 bg-up/5 p-4">
                    <div className="text-[11px] font-semibold text-up">硬风控红线禁止</div>
                    <div className="mt-2 text-xs font-bold leading-relaxed text-ink1">
                      {profile.forbiddenAction}
                    </div>
                    <div className="mt-1 text-[11px] text-ink2">
                      交易参谋与策略赛马自动联动执行，防止逆势重仓吃大面
                    </div>
                  </div>

                  <div className="rounded-xl border border-hairline bg-subtle/40 p-4 sm:col-span-2">
                    <div className="text-[11px] font-semibold text-ink2">操盘纪律执行说明</div>
                    <p className="mt-1.5 text-xs leading-relaxed text-ink1">
                      {profile.disciplineNote}
                    </p>
                  </div>
                </motion.div>
              </AnimatePresence>
            </div>
          </SpotlightCard>
        </RevealBlock>
      </div>
    </section>
  );
}
