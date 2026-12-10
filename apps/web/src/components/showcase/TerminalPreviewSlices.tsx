"use client";

import { useEffect, useState } from "react";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import {
  Activity,
  Flame,
  Pause,
  Play,
  Scale,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import { DefenseMicroTheater } from "./DefenseMicroTheater";

export type PreviewSliceKey = "auction" | "defense" | "hotmoney" | "advisor";

interface SliceMeta {
  key: PreviewSliceKey;
  label: string;
  shortLabel: string;
  badge: string;
  icon: typeof Activity;
}

const SLICE_CATALOG: Record<PreviewSliceKey, SliceMeta> = {
  auction: {
    key: "auction",
    label: "09:25 竞价矩阵",
    shortLabel: "竞价矩阵",
    badge: "早盘定格",
    icon: Flame,
  },
  defense: {
    key: "defense",
    label: "买点与结构防守",
    shortLabel: "买点防守",
    badge: "分批止盈剧场",
    icon: ShieldCheck,
  },
  hotmoney: {
    key: "hotmoney",
    label: "龙虎游资与异动",
    shortLabel: "游资异动",
    badge: "席位排雷",
    icon: Activity,
  },
  advisor: {
    key: "advisor",
    label: "交易参谋双视角",
    shortLabel: "参谋双视角",
    badge: "人工审批",
    icon: Scale,
  },
};

const AUCTION_DEMO_ROWS = [
  {
    name: "算力液冷核心",
    code: "示范 · 领涨前排",
    aucPct: "+3.42%",
    seal: "09:25 承接增强",
    score: 88,
    tier: "核心候选",
    tierCls: "border-up/45 bg-up/15 text-up",
  },
  {
    name: "国产芯片中军",
    code: "示范 · 分歧转强",
    aucPct: "+2.15%",
    seal: "温和放量换手",
    score: 81,
    tier: "重点盯盘",
    tierCls: "border-optic/45 bg-optic/15 text-optic",
  },
  {
    name: "跟风后排情绪股",
    code: "示范 · 高开缩量",
    aucPct: "+7.85%",
    seal: "封单撤单偏弱",
    score: 46,
    tier: "风控回避",
    tierCls: "border-purpleWarn/45 bg-purpleWarn/15 text-purpleWarn",
  },
];

function AuctionSlicePanel() {
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline pb-2.5 text-[11px]">
        <div className="flex items-center gap-2">
          <span className="h-2 w-2 animate-pulse rounded-full bg-up" />
          <span className="font-bold text-ink1">主线分歧弱转强 · 09:25 定格打分</span>
        </div>
        <span className="font-mono-num rounded border border-gold/40 bg-gold/10 px-1.5 py-0.5 text-[10.5px] text-gold">
          情绪：启动期 · 仓位上限 50%
        </span>
      </div>

      <div className="space-y-1.5">
        {AUCTION_DEMO_ROWS.map((row, idx) => (
          <motion.div
            key={row.name}
            initial={{ opacity: 0, x: -10 }}
            animate={{ opacity: 1, x: 0 }}
            transition={{ type: "spring", stiffness: 220, damping: 24, delay: idx * 0.08 }}
            className="grid grid-cols-[1.35fr_0.75fr_1fr_0.55fr_0.8fr] items-center gap-2 rounded-lg border border-hairline/80 bg-subtle/45 px-2.5 py-2 text-[11px]"
          >
            <div className="min-w-0">
              <div className="truncate font-semibold text-ink1">{row.name}</div>
              <div className="truncate text-[10px] text-ink2">{row.code}</div>
            </div>
            <div className="font-mono-num font-bold text-up">{row.aucPct}</div>
            <div className="truncate text-[10.5px] text-ink2">{row.seal}</div>
            <div className="font-mono-num text-right font-semibold text-ink1">{row.score}分</div>
            <div className="flex justify-end">
              <span className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold ${row.tierCls}`}>
                {row.tier}
              </span>
            </div>
          </motion.div>
        ))}
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-hairline/70 bg-app/55 px-2.5 py-1.5 text-[10.5px] text-ink2">
        <span>09:20→09:25 封单变化追踪 · 历史分桶概率校准</span>
        <span className="font-mono-num text-optic">真实开盘价回测口径</span>
      </div>
    </div>
  );
}

function HotmoneySlicePanel() {
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline pb-2 text-[11px]">
        <span className="font-bold text-ink1">龙虎游资在场持仓 × 未来十日异动安全空间</span>
        <span className="font-mono-num text-[10.5px] text-gold">30 日席位胜率追踪</span>
      </div>

      <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
        <div className="space-y-1.5 rounded-lg border border-hairline/80 bg-subtle/45 p-2.5 text-[11px]">
          <div className="flex items-center justify-between text-[10.5px] font-semibold text-ink1">
            <span>新生代游资席位胜率榜</span>
            <span className="text-ink2">自动过滤拉萨</span>
          </div>
          {[
            { seat: "主流一线游资席位", win: "78.5%", hold: "高置信在场", cls: "text-up" },
            { seat: "新生代量化协同席", win: "71.4%", hold: "主买净流入", cls: "text-optic" },
            { seat: "高频散户扎堆席位", win: "自动降权", hold: "拥挤预警", cls: "text-ink2" },
          ].map((s, i) => (
            <motion.div
              key={s.seat}
              initial={{ opacity: 0, y: 6 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ delay: i * 0.08 }}
              className="flex items-center justify-between rounded bg-panel/70 px-2 py-1.5"
            >
              <span className="truncate text-ink1">{s.seat}</span>
              <span className={`font-mono-num shrink-0 font-semibold ${s.cls}`}>
                {s.win} · {s.hold}
              </span>
            </motion.div>
          ))}
        </div>

        <div className="space-y-2 rounded-lg border border-hairline/80 bg-subtle/45 p-2.5 text-[11px]">
          <div className="flex items-center justify-between text-[10.5px] font-semibold text-ink1">
            <span>严重异动双红线推演</span>
            <span className="font-mono-num text-gold">10日 / 30日</span>
          </div>
          <div>
            <div className="font-mono-num flex justify-between text-[10px] text-ink2">
              <span>10 日累计偏离空间</span>
              <span className="text-ink1">68.4% / 100%</span>
            </div>
            <div className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-panel">
              <motion.div
                initial={{ width: "0%" }}
                animate={{ width: "68.4%" }}
                transition={{ type: "spring", stiffness: 120, damping: 20 }}
                className="h-full rounded-full bg-gradient-to-r from-optic via-gold to-up"
              />
            </div>
          </div>
          <div className="grid grid-cols-2 gap-1.5 text-[10px]">
            <div className="rounded bg-panel/70 p-1.5">
              <div className="text-ink2">次日安全上限</div>
              <div className="font-mono-num font-bold text-up">+6.42%</div>
            </div>
            <div className="rounded bg-panel/70 p-1.5">
              <div className="text-ink2">T+2 滚出释放</div>
              <div className="font-mono-num font-bold text-optic">+9.80%</div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

function AdvisorSlicePanel() {
  return (
    <div className="space-y-2.5">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline pb-2 text-[11px]">
        <div className="flex items-center gap-1.5">
          <Sparkles className="h-3.5 w-3.5 text-optic" />
          <span className="font-bold text-ink1">交易参谋双视角研判 · 调参审批闭环</span>
        </div>
        <span className="rounded border border-optic/40 bg-optic/10 px-1.5 py-0.5 text-[10px] text-optic">
          人工审批后写回
        </span>
      </div>

      <div className="grid grid-cols-1 gap-2 text-[11px] sm:grid-cols-2">
        <motion.div
          initial={{ opacity: 0, x: -10 }}
          animate={{ opacity: 1, x: 0 }}
          transition={{ type: "spring", stiffness: 200, damping: 22 }}
          className="rounded-lg border border-up/35 bg-up/5 p-2.5"
        >
          <div className="font-semibold text-up">多头进攻视角（主线与赔率）</div>
          <p className="mt-1 leading-relaxed text-ink2">
            所属主线题材连续资金净流入，缩量回踩 5 日均线企稳。若早盘竞价温和红开 +1%~+3.5%，可在总仓上限内分批低吸。
          </p>
        </motion.div>
        <motion.div
          initial={{ opacity: 0, x: 10 }}
          animate={{ opacity: 1, x: 0 }}
          transition={{ type: "spring", stiffness: 200, damping: 22, delay: 0.1 }}
          className="rounded-lg border border-purpleWarn/35 bg-purpleWarn/5 p-2.5"
        >
          <div className="font-semibold text-purpleWarn">冷血风控视角（排雷与证伪）</div>
          <p className="mt-1 leading-relaxed text-ink2">
            若早盘高开超 +5.5% 致一致过热，或板块助攻不足 3 家，坚决放弃追高；收盘有效跌破 10 日结构防守线无条件止损。
          </p>
        </motion.div>
      </div>

      <motion.div
        initial={{ opacity: 0, y: 6 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ delay: 0.2 }}
        className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-gold/35 bg-gold/10 px-2.5 py-1.5 text-[10.5px]"
      >
        <span className="font-medium text-gold">
          待确认提案：低吸区间 + 结构止损规则 · 支持行内调参后一键落盘
        </span>
        <span className="rounded bg-optic/20 px-1.5 py-0.5 text-[10px] font-semibold text-optic">
          错题账本持续归因
        </span>
      </motion.div>
    </div>
  );
}

export interface TerminalPreviewSlicesProps {
  slices?: PreviewSliceKey[];
  defaultSlice?: PreviewSliceKey;
  compact?: boolean;
  autoPlay?: boolean;
  intervalMs?: number;
  instanceId?: string;
}

export function TerminalPreviewSlices({
  slices = ["auction", "defense", "hotmoney", "advisor"],
  defaultSlice,
  compact = false,
  autoPlay = false,
  intervalMs = 6000,
  instanceId = "preview",
}: TerminalPreviewSlicesProps) {
  const reduced = useReducedMotion();
  const initial = defaultSlice && slices.includes(defaultSlice) ? defaultSlice : slices[0] ?? "auction";
  const [active, setActive] = useState<PreviewSliceKey>(initial);
  const [playing, setPlaying] = useState(Boolean(autoPlay));
  const [hovered, setHovered] = useState(false);

  const shouldCycle = autoPlay && playing && !hovered && !reduced && slices.length > 1;

  useEffect(() => {
    if (!shouldCycle) return;
    const timer = window.setInterval(() => {
      setActive((cur) => {
        const idx = slices.indexOf(cur);
        return slices[(idx + 1) % slices.length] ?? slices[0] ?? "auction";
      });
    }, intervalMs);
    return () => window.clearInterval(timer);
  }, [shouldCycle, slices, intervalMs]);

  const handleSelectTab = (key: PreviewSliceKey) => {
    setActive(key);
    if (autoPlay) setPlaying(false);
  };

  return (
    <div
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
      className="panel-card relative overflow-hidden border border-line-strong/80 bg-panel/95 shadow-2xl"
    >
      {/* Sleek Auto-Play Progress Hairline */}
      {autoPlay && (
        <div className="h-[2px] w-full bg-subtle/80">
          {shouldCycle ? (
            <motion.div
              key={`${active}-bar`}
              initial={{ scaleX: 0 }}
              animate={{ scaleX: 1 }}
              transition={{ duration: intervalMs / 1000, ease: "linear" }}
              style={{ transformOrigin: "0% 50%" }}
              className="h-full w-full bg-gradient-to-r from-up via-gold to-optic"
            />
          ) : (
            <div className="h-full w-1/3 bg-optic/35" />
          )}
        </div>
      )}

      {/* Terminal Window Chrome + Spring Sliding Tab Pill */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline bg-rail/90 px-3 py-2">
        <div className="flex flex-wrap items-center gap-1" role="tablist" aria-label="工作台核心场景预览">
          {slices.map((key) => {
            const meta = SLICE_CATALOG[key];
            const Icon = meta.icon;
            const isActive = active === key;
            return (
              <button
                key={key}
                type="button"
                role="tab"
                aria-selected={isActive}
                onClick={() => handleSelectTab(key)}
                className={`relative inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-[11px] font-semibold transition-colors ${
                  isActive ? "text-ink1" : "text-ink2 hover:text-ink1"
                }`}
              >
                {isActive && (
                  <motion.span
                    layoutId={`slice-pill-${instanceId}`}
                    transition={{ type: "spring", stiffness: 360, damping: 30 }}
                    className="absolute inset-0 rounded-md border border-optic/50 bg-optic/15 shadow-sm"
                  />
                )}
                <Icon className={`relative z-10 h-3.5 w-3.5 ${isActive ? "text-optic" : "text-ink2"}`} />
                <span className="relative z-10">{compact ? meta.shortLabel : meta.label}</span>
              </button>
            );
          })}
        </div>

        <div className="flex items-center gap-1.5">
          {autoPlay && (
            <button
              type="button"
              onClick={() => setPlaying((p) => !p)}
              title={playing ? "暂停自动演播" : "恢复自动演播"}
              className="inline-flex items-center gap-1 rounded border border-hairline bg-subtle/80 px-1.5 py-0.5 text-[10px] text-ink2 transition-colors hover:border-optic/50 hover:text-ink1"
            >
              {playing ? <Pause className="h-2.5 w-2.5" /> : <Play className="h-2.5 w-2.5" />}
              <span>{playing ? (hovered ? "悬停暂停" : "自动演播") : "手动控制"}</span>
            </button>
          )}
          <span className="font-mono-num rounded border border-hairline bg-subtle/80 px-1.5 py-0.5 text-[10px] text-ink2">
            示范界面 · {SLICE_CATALOG[active].badge}
          </span>
        </div>
      </div>

      {/* Active Slice Viewport with Smooth Cross-Fade */}
      <div className={compact ? "p-3.5" : "p-4 sm:p-5"}>
        <AnimatePresence mode="wait">
          <motion.div
            key={active}
            initial={reduced ? false : { opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            exit={reduced ? undefined : { opacity: 0, y: -6 }}
            transition={{ duration: 0.2, ease: "easeOut" }}
          >
            {active === "auction" && <AuctionSlicePanel />}
            {active === "defense" && <DefenseMicroTheater />}
            {active === "hotmoney" && <HotmoneySlicePanel />}
            {active === "advisor" && <AdvisorSlicePanel />}
          </motion.div>
        </AnimatePresence>
      </div>
    </div>
  );
}
