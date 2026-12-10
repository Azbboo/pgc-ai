"use client";

import { useState } from "react";
import {
  Activity,
  Flame,
  Scale,
  ShieldCheck,
  Sparkles,
  TrendingUp,
} from "lucide-react";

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
    badge: "分批止盈",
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
    sectorScore: "18.6",
    score: 88,
    tier: "核心候选",
    tierCls: "border-up/45 bg-up/15 text-up",
  },
  {
    name: "国产芯片中军",
    code: "示范 · 分歧转强",
    aucPct: "+2.15%",
    seal: "温和放量换手",
    sectorScore: "16.2",
    score: 81,
    tier: "重点盯盘",
    tierCls: "border-optic/45 bg-optic/15 text-optic",
  },
  {
    name: "跟风后排情绪股",
    code: "示范 · 高开缩量",
    aucPct: "+7.85%",
    seal: "封单撤单偏弱",
    sectorScore: "9.4",
    score: 46,
    tier: "风控回避",
    tierCls: "border-purpleWarn/45 bg-purpleWarn/15 text-purpleWarn",
  },
];

const CANDLES = [
  { x: 26, o: 146, c: 140, h: 135, l: 152, vol: 18 },
  { x: 52, o: 140, c: 143, h: 136, l: 148, vol: 14 },
  { x: 78, o: 143, c: 134, h: 129, l: 146, vol: 22 },
  { x: 104, o: 134, c: 102, h: 102, l: 136, vol: 52, highlight: "burst" },
  { x: 130, o: 106, c: 112, h: 99, l: 117, vol: 32 },
  { x: 156, o: 112, c: 115, h: 108, l: 121, vol: 20, highlight: "dip" },
  { x: 182, o: 114, c: 100, h: 96, l: 116, vol: 34 },
  { x: 208, o: 100, c: 86, h: 82, l: 103, vol: 42 },
  { x: 234, o: 86, c: 71, h: 67, l: 89, vol: 46, highlight: "tp" },
  { x: 260, o: 72, c: 76, h: 66, l: 81, vol: 26 },
  { x: 286, o: 75, c: 58, h: 53, l: 78, vol: 48 },
  { x: 312, o: 58, c: 48, h: 44, l: 61, vol: 44 },
];

const MA5_LINE =
  "26,142 52,141 78,137 104,120 130,115 156,113 182,107 208,97 234,85 260,78 286,69 312,59";
const MA10_LINE =
  "26,147 52,146 78,143 104,132 130,126 156,123 182,118 208,111 234,102 260,94 286,86 312,77";

function AuctionSlicePanel() {
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline pb-2.5 text-[11px]">
        <div className="flex items-center gap-2">
          <span className="h-2 w-2 rounded-full bg-up" />
          <span className="font-bold text-ink1">主线分歧弱转强 · 09:25 定格打分</span>
        </div>
        <div className="font-mono-num flex items-center gap-2 text-[10.5px]">
          <span className="rounded border border-gold/40 bg-gold/10 px-1.5 py-0.5 text-gold">
            情绪：启动期 · 仓位上限 50%
          </span>
        </div>
      </div>

      <div className="space-y-1.5">
        {AUCTION_DEMO_ROWS.map((row) => (
          <div
            key={row.name}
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
          </div>
        ))}
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-hairline/70 bg-app/55 px-2.5 py-1.5 text-[10.5px] text-ink2">
        <span>09:20→09:25 封单变化追踪 · 历史分桶概率校准</span>
        <span className="font-mono-num text-optic">真实开盘价回测口径</span>
      </div>
    </div>
  );
}

function DefenseSlicePanel() {
  return (
    <div className="space-y-2.5">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline pb-2 text-[11px]">
        <div className="flex items-center gap-2">
          <TrendingUp className="h-3.5 w-3.5 text-up" />
          <span className="font-bold text-ink1">研选作战池 · 三重门控与分批止盈防守</span>
        </div>
        <span className="rounded border border-up/45 bg-up/15 px-1.5 py-0.5 text-[10px] font-semibold text-up">
          三重门控通过
        </span>
      </div>

      <svg
        viewBox="0 0 340 185"
        className="h-[158px] w-full select-none"
        role="img"
        aria-label="分批止盈与双层结构防守示意走势"
      >
        <defs>
          <linearGradient id="pgcDefenseZone" x1="0" y1="0" x2="1" y2="0">
            <stop offset="0%" stopColor="rgb(var(--gold-rgb))" stopOpacity="0.06" />
            <stop offset="50%" stopColor="rgb(var(--gold-rgb))" stopOpacity="0.2" />
            <stop offset="100%" stopColor="rgb(var(--gold-rgb))" stopOpacity="0.06" />
          </linearGradient>
        </defs>

        {[36, 72, 108, 144].map((y) => (
          <line
            key={y}
            x1="8"
            y1={y}
            x2="332"
            y2={y}
            stroke="currentColor"
            className="text-ink2/10"
            strokeWidth="1"
            strokeDasharray="3 4"
          />
        ))}

        {/* Split TP Target Line */}
        <line
          x1="150"
          y1="71"
          x2="332"
          y2="71"
          stroke="rgb(var(--up-rgb))"
          strokeWidth="1.1"
          strokeDasharray="4 3"
          strokeOpacity="0.75"
        />
        <text x="330" y="67" textAnchor="end" fill="rgb(var(--up-rgb))" fontSize="8.5" fontWeight="700">
          分批止盈位 +10%（锁半仓移保本）
        </text>

        {/* Gold Dip Band & Structural Stop */}
        <rect x="122" y="108" width="64" height="16" rx="3" fill="url(#pgcDefenseZone)" />
        <line
          x1="122"
          y1="124"
          x2="332"
          y2="124"
          stroke="rgb(var(--gold-rgb))"
          strokeWidth="1.1"
          strokeDasharray="4 3"
          strokeOpacity="0.75"
        />
        <text x="330" y="134" textAnchor="end" fill="rgb(var(--gold-rgb))" fontSize="8.5" fontWeight="600">
          收盘结构防守（防盘中假洗出）
        </text>

        <polyline fill="none" stroke="rgb(var(--gold-rgb))" strokeWidth="1.4" points={MA10_LINE} />
        <polyline fill="none" stroke="rgb(var(--optic-rgb))" strokeWidth="1.7" points={MA5_LINE} />

        {CANDLES.map((k, i) => {
          const isUp = k.c <= k.o;
          const fill = isUp ? "rgb(var(--up-rgb))" : "rgb(var(--down-rgb))";
          const top = Math.min(k.o, k.c);
          const h = Math.max(3, Math.abs(k.c - k.o));
          const vh = Math.round(k.vol * 0.45);
          return (
            <g key={i}>
              <line x1={k.x} y1={k.h} x2={k.x} y2={k.l} stroke={fill} strokeWidth="1.35" />
              <rect x={k.x - 4.5} y={top} width="9" height={h} rx="1.2" fill={fill} />
              <rect
                x={k.x - 4}
                y={180 - vh}
                width="8"
                height={vh}
                rx="1"
                fill={k.highlight === "dip" ? "rgb(var(--gold-rgb))" : fill}
                fillOpacity={k.highlight === "dip" ? "0.85" : "0.38"}
              />
            </g>
          );
        })}
      </svg>

      <div className="grid grid-cols-3 gap-2 text-[10.5px]">
        <div className="rounded-lg border border-hairline/80 bg-subtle/45 px-2.5 py-1.5">
          <div className="text-ink2">第一分批目标</div>
          <div className="font-mono-num mt-0.5 font-bold text-up">+8% ~ +10% 锁半仓</div>
        </div>
        <div className="rounded-lg border border-hairline/80 bg-subtle/45 px-2.5 py-1.5">
          <div className="text-ink2">结构防守机制</div>
          <div className="font-mono-num mt-0.5 font-bold text-gold">收盘确认 + 保本上移</div>
        </div>
        <div className="rounded-lg border border-hairline/80 bg-subtle/45 px-2.5 py-1.5">
          <div className="text-ink2">状态自动流转</div>
          <div className="font-mono-num mt-0.5 font-bold text-optic">观察 → 触发 → 持仓</div>
        </div>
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
          ].map((s) => (
            <div key={s.seat} className="flex items-center justify-between rounded bg-panel/70 px-2 py-1.5">
              <span className="truncate text-ink1">{s.seat}</span>
              <span className={`font-mono-num shrink-0 font-semibold ${s.cls}`}>
                {s.win} · {s.hold}
              </span>
            </div>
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
              <div className="h-full w-[68%] rounded-full bg-gold" />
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

      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 text-[11px]">
        <div className="rounded-lg border border-up/35 bg-up/5 p-2.5">
          <div className="font-semibold text-up">多头进攻视角（主线与赔率）</div>
          <p className="mt-1 leading-relaxed text-ink2">
            所属主线题材连续资金净流入，缩量回踩 5 日均线企稳。若早盘竞价温和红开 +1%~+3.5%，可在总仓上限内分批低吸。
          </p>
        </div>
        <div className="rounded-lg border border-purpleWarn/35 bg-purpleWarn/5 p-2.5">
          <div className="font-semibold text-purpleWarn">冷血风控视角（排雷与证伪）</div>
          <p className="mt-1 leading-relaxed text-ink2">
            若早盘高开超 +5.5% 致一致过热，或板块助攻不足 3 家，坚决放弃追高；收盘有效跌破 10 日结构防守线无条件止损。
          </p>
        </div>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-gold/35 bg-gold/10 px-2.5 py-1.5 text-[10.5px]">
        <span className="font-medium text-gold">
          待确认提案：低吸区间 + 结构止损规则 · 支持行内调参后一键落盘
        </span>
        <span className="rounded bg-optic/20 px-1.5 py-0.5 text-[10px] font-semibold text-optic">
          错题账本持续归因
        </span>
      </div>
    </div>
  );
}

export interface TerminalPreviewSlicesProps {
  slices?: PreviewSliceKey[];
  defaultSlice?: PreviewSliceKey;
  compact?: boolean;
}

export function TerminalPreviewSlices({
  slices = ["auction", "defense", "hotmoney", "advisor"],
  defaultSlice,
  compact = false,
}: TerminalPreviewSlicesProps) {
  const initial = defaultSlice && slices.includes(defaultSlice) ? defaultSlice : slices[0] ?? "auction";
  const [active, setActive] = useState<PreviewSliceKey>(initial);

  return (
    <div className="panel-card overflow-hidden border border-line-strong/80 bg-panel/95 shadow-2xl">
      {/* Terminal Window Chrome + Interactive Slice Tabs */}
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
                onClick={() => setActive(key)}
                className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-[11px] font-semibold transition-all ${
                  isActive
                    ? "border border-optic/50 bg-optic/15 text-ink1 shadow-sm"
                    : "border border-transparent text-ink2 hover:bg-subtle/70 hover:text-ink1"
                }`}
              >
                <Icon className={`h-3.5 w-3.5 ${isActive ? "text-optic" : "text-ink2"}`} />
                <span>{compact ? meta.shortLabel : meta.label}</span>
              </button>
            );
          })}
        </div>

        <span className="font-mono-num rounded border border-hairline bg-subtle/80 px-1.5 py-0.5 text-[10px] text-ink2">
          示范界面 · {SLICE_CATALOG[active].badge}
        </span>
      </div>

      {/* Active Slice Viewport */}
      <div className={compact ? "p-3.5" : "p-4 sm:p-5"}>
        {active === "auction" && <AuctionSlicePanel />}
        {active === "defense" && <DefenseSlicePanel />}
        {active === "hotmoney" && <HotmoneySlicePanel />}
        {active === "advisor" && <AdvisorSlicePanel />}
      </div>
    </div>
  );
}
