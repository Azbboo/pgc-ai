"use client";

import { Flame, ShieldAlert, Snowflake, Sparkles, TrendingUp } from "lucide-react";
import { SpotlightCard } from "./AboutMotionPrimitives";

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
    forbiddenAction: "回避尾盘孤立拉升的跟风股",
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
    disciplineNote: "示例总仓上限抬升至 70%。持仓触及分批止盈位后，余仓防守线上移到成本价。",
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
    headline: "暂停新开仓 · 复盘已有交易",
    focusStrategies: ["全主战策略自动屏蔽", "盘后错题归因复盘"],
    disciplineNote: "跌停家数增加、炸板集中出现时，示例仓位上限降至 0%，暂停生成新开仓计划。",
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
  const profile = MOOD_PROFILES.find((m) => m.key === activeMood) ?? MOOD_PROFILES[1];
  return (
    <section id="mood-sandbox" className="scroll-mt-12 border-b border-hairline py-10 sm:py-14">
      <div className="mb-5 flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-2xl font-bold tracking-tight">情绪闸门</h2>
        <p className="text-sm text-ink2">切换五档市场情绪，比较同一套计划的仓位上限。仅作示例。</p>
      </div>
      <SpotlightCard spotlightTone="mood">
        <div role="group" aria-label="情绪周期风控沙盘切换" className="grid grid-cols-5 divide-x divide-hairline border-b border-hairline">
          {MOOD_PROFILES.map(({ key, label, icon: Icon, toneText, toneBar }) => (
            <button
              key={key}
              type="button"
              aria-pressed={activeMood === key}
              onClick={() => onChangeMood(key)}
              className="relative flex flex-col items-center justify-center gap-2 py-3 text-[11px] text-ink2 hover:bg-subtle aria-pressed:bg-subtle aria-pressed:font-semibold aria-pressed:text-ink1 sm:flex-row sm:text-sm"
            >
              <Icon size={16} className={toneText} />{label}
              {activeMood === key && <span className={`absolute inset-x-0 bottom-0 h-0.5 ${toneBar}`} />}
            </button>
          ))}
        </div>
        <div className="grid divide-y divide-hairline md:grid-cols-[2fr_3fr] md:divide-x md:divide-y-0" aria-live="polite">
          <div className="p-5 sm:p-7">
            <div className="flex items-center justify-between text-xs">
              <span className="text-ink2">示例总仓位上限</span>
              <span className={`rounded border px-2 py-1 ${profile.toneBadge} !text-ink1`}>
                {profile.allowNewBuy ? "允许新开仓" : "暂停新开仓"}
              </span>
            </div>
            <div className="font-mono-num my-3 flex items-baseline justify-between tabular-nums">
              <b className="text-4xl">{profile.capPct}%</b>
              <span className="text-xs text-ink2">{profile.tempRange}</span>
            </div>
            <div
              role="meter" aria-label="总仓位上限" aria-valuenow={profile.capPct} aria-valuemin={0} aria-valuemax={100}
              className="relative h-2 overflow-hidden bg-subtle"
            >
              <div className={`h-full motion-safe:transition-[width] motion-safe:duration-300 ${profile.toneBar}`} style={{ width: profile.capPct + "%" }} />
              <div className="absolute inset-0 grid grid-cols-10 divide-x divide-panel" aria-hidden>
                {Array.from({ length: 10 }, (_, i) => <i key={i} />)}
              </div>
            </div>
            <div className="font-mono-num mt-2 flex justify-between text-[11px] tabular-nums text-ink2">
              <span>0%</span><span>25%</span><span>50%</span><span>75%</span><span>100%</span>
            </div>
          </div>
          <div className="space-y-3 p-5 sm:p-7">
            <h3 className="text-base font-semibold">{profile.headline}</h3>
            <p className="text-[13px] leading-relaxed text-ink2">{profile.disciplineNote}</p>
            <p className="text-xs">{profile.focusStrategies.join("  /  ")}</p>
            <p className="border-l-2 border-gold pl-2 text-xs">{profile.forbiddenAction}</p>
          </div>
        </div>
      </SpotlightCard>
    </section>
  );
}
