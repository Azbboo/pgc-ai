"use client";

import { Check, ChevronRight, Lock, Plus, TrendingUp } from "lucide-react";
import { fmtPct } from "@/lib/formatters";
import type {
  DiffusionBranchNode,
  DiffusionParentNode,
  DiffusionStageKey,
  DiffusionStockPoolItem,
} from "@/types/terminal";

export interface DisplayStockCard extends DiffusionStockPoolItem {
  cardId: string;
  branchIds: string[];
  parentIds: string[];
}

export function safeNum(v: number | undefined | null, fallback = 0): number {
  return typeof v === "number" && Number.isFinite(v) ? v : fallback;
}

function isFiniteNum(v: number | undefined | null): v is number {
  return typeof v === "number" && Number.isFinite(v);
}

function fmtCoveragePct(v: number | undefined | null): string {
  return isFiniteNum(v) ? fmtPct(v) : "—";
}

function pctTone(v: number | undefined | null): string {
  if (!isFiniteNum(v) || v === 0) return "text-ink2";
  return v > 0 ? "text-up" : "text-down";
}

export function stageAccent(stage: DiffusionStageKey | "UNKNOWN"): {
  border: string;
  pill: string;
  stroke: string;
  dashed: boolean;
} {
  if (stage === "UNKNOWN") {
    return {
      border: "border-l-hairline",
      pill: "border-transparent bg-subtle text-ink2",
      stroke: "#64748B",
      dashed: true,
    };
  }
  if (stage === "IGNITING") {
    return {
      border: "border-l-gold",
      pill: "border-gold/50 bg-gold/15 text-gold",
      stroke: "rgb(var(--gold-rgb))",
      dashed: false,
    };
  }
  if (stage === "LURKING") {
    return {
      border: "border-l-optic",
      pill: "border-optic/50 bg-optic/15 text-optic",
      stroke: "rgb(var(--optic-rgb))",
      dashed: true,
    };
  }
  return {
    border: "border-l-up",
    pill: "border-up/50 bg-up/15 text-up",
    stroke: "rgb(var(--up-rgb))",
    dashed: false,
  };
}

export function roleBadgeStyle(roleType: "ANCHOR" | "CATCHUP" | "LURK"): {
  pill: string;
  stroke: string;
  dashed: boolean;
} {
  if (roleType === "ANCHOR") {
    return {
      pill: "border-up/45 bg-up/15 text-up",
      stroke: "rgb(var(--up-rgb))",
      dashed: false,
    };
  }
  if (roleType === "CATCHUP") {
    return {
      pill: "border-gold/50 bg-gold/15 text-gold",
      stroke: "rgb(var(--gold-rgb))",
      dashed: false,
    };
  }
  return {
    pill: "border-optic/45 bg-optic/15 text-optic",
    stroke: "rgb(var(--optic-rgb))",
    dashed: true,
  };
}

interface ParentCardProps {
  parent: DiffusionParentNode;
  branchCount: number;
  singleParentMode: boolean;
  lensDesc: string;
  dimmed: boolean;
  registerNode: (id: string, el: HTMLElement | null) => void;
  onFocusParent: (label: string) => void;
  onHover: (id: string | null, hint: string | null) => void;
}

export function DiffusionParentCard({
  parent: p,
  branchCount,
  singleParentMode,
  lensDesc,
  dimmed,
  registerNode,
  onFocusParent,
  onHover,
}: ParentCardProps) {
  const upToday = safeNum(p.pct_chg) >= 0;
  const cum5Text = fmtCoveragePct(p.cum_5d_pct);
  const cum10Text = fmtCoveragePct(p.cum_10d_pct);

  if (singleParentMode) {
    return (
      <div
        ref={(el) => registerNode(p.id, el)}
        onMouseEnter={() =>
          onHover(
            p.id,
            `【母主线 · ${p.label}（${p.tier_tag}）】今日 ${fmtPct(p.pct_chg)}，5日 ${cum5Text} / 10日 ${cum10Text}，${p.zt_count}只涨停`
          )
        }
        onMouseLeave={() => onHover(null, null)}
        className={`panel-card sticky top-2 rounded-xl border-l-[3px] border-l-up p-3.5 transition-all ${
          dimmed ? "opacity-45" : "opacity-100"
        }`}
      >
        <div className="flex items-center justify-between gap-2">
          <span className="rounded border border-up/45 bg-up/15 px-1.5 py-0.5 text-[10px] font-bold text-up">
            {p.tier_tag}
          </span>
          <span className="rounded bg-subtle px-1.5 py-0.5 text-[10px] font-medium text-ink2">
            {p.trend_pos}
          </span>
        </div>

        <h3 className="mt-2.5 text-base font-extrabold tracking-tight text-ink1">{p.label}</h3>

        <div className="mt-3 grid grid-cols-2 gap-2">
          <div className="rounded-lg border border-hairline bg-subtle/70 px-2.5 py-2">
            <div className="text-[10px] text-ink2">今日涨幅</div>
            <div className={`font-mono-num mt-0.5 text-sm font-bold ${upToday ? "text-up" : "text-down"}`}>
              {fmtPct(p.pct_chg)}
            </div>
          </div>
          <div className="rounded-lg border border-hairline bg-subtle/70 px-2.5 py-2">
            <div className="text-[10px] text-ink2">近 5 日累计</div>
            <div className={`font-mono-num mt-0.5 text-sm font-bold ${pctTone(p.cum_5d_pct)}`}>
              {cum5Text}
            </div>
          </div>
          <div className="rounded-lg border border-hairline bg-subtle/70 px-2.5 py-2">
            <div className="text-[10px] text-ink2">近 10 日累计</div>
            <div className={`font-mono-num mt-0.5 text-xs font-bold ${pctTone(p.cum_10d_pct)}`}>
              {cum10Text}
            </div>
          </div>
          <div className="rounded-lg border border-hairline bg-subtle/70 px-2.5 py-2">
            <div className="text-[10px] text-ink2">涨停梯队</div>
            <div className="font-mono-num mt-0.5 text-xs font-bold text-gold">{p.zt_count} 涨停</div>
          </div>
        </div>

        {p.coverage_note && (
          <p className="mt-2 text-[10px] leading-relaxed text-ink2">{p.coverage_note}</p>
        )}

        {p.catalyst_reason && (
          <p className="mt-3 rounded-lg border border-hairline bg-rail/80 px-2.5 py-2 text-[11px] leading-relaxed text-ink2">
            {p.catalyst_reason}
          </p>
        )}

        <div className="mt-3 flex items-center justify-between border-t border-hairline pt-2.5 text-[11px] text-ink2">
          <span>当前视角匹配细分</span>
          <span className="font-mono-num font-bold text-optic">{branchCount} 条分支 ➔</span>
        </div>
        <p className="mt-1.5 text-[10px] leading-relaxed text-ink2/85">{lensDesc}</p>
      </div>
    );
  }

  return (
    <button
      type="button"
      ref={(el) => registerNode(p.id, el)}
      onClick={() => onFocusParent(p.label)}
      onMouseEnter={() =>
        onHover(
          p.id,
          `【母主线 · ${p.label}】今日 ${fmtPct(p.pct_chg)} / 5日 ${cum5Text} · 点击聚焦查看单主线大图`
        )
      }
      onMouseLeave={() => onHover(null, null)}
      className={`panel-card w-full rounded-xl border-l-[3px] border-l-up p-2.5 text-left transition-all hover:border-optic/60 ${
        dimmed ? "opacity-35" : "opacity-100"
      }`}
    >
      <div className="flex items-center justify-between gap-1">
        <span className="truncate text-[13px] font-bold text-ink1">{p.label}</span>
        <span className="shrink-0 rounded bg-up/15 px-1.5 py-0.5 text-[11px] font-semibold text-up">
          {p.tier_tag}
        </span>
      </div>
      <div className="font-mono-num mt-1.5 flex items-center justify-between text-[11px]">
        <span className={upToday ? "font-bold text-up" : "font-bold text-down"}>今 {fmtPct(p.pct_chg)}</span>
        <span className={pctTone(p.cum_5d_pct)}>5日 {cum5Text}</span>
        <span className="text-gold">{p.zt_count}板</span>
      </div>
      <div className="mt-1 flex items-center justify-between text-[10px] text-ink2">
        <span>{branchCount} 条细分</span>
        <span className="text-optic">点此聚焦 ➔</span>
      </div>
    </button>
  );
}

interface BranchCardProps {
  branch: DiffusionBranchNode;
  poolCount: number;
  isLocked: boolean;
  dimmed: boolean;
  registerNode: (id: string, el: HTMLElement | null) => void;
  onToggleLock: () => void;
  onHover: (id: string | null, hint: string | null) => void;
}

export function DiffusionBranchCard({
  branch: b,
  poolCount,
  isLocked,
  dimmed,
  registerNode,
  onToggleLock,
  onHover,
}: BranchCardProps) {
  const st = stageAccent(b.stage_key);
  const lag5 = isFiniteNum(b.lag_vs_parent_5d) ? b.lag_vs_parent_5d : null;

  return (
    <div
      role="button"
      tabIndex={0}
      ref={(el) => registerNode(b.id, el)}
      onClick={onToggleLock}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          onToggleLock();
        }
      }}
      onMouseEnter={() => onHover(b.id, `【细分 · ${b.label}（${b.stage_label}）】${b.lens_reason || b.stage_hint}`)}
      onMouseLeave={() => onHover(null, null)}
      className={`panel-card cursor-pointer rounded-xl border-l-[3px] p-3 transition-all ${st.border} ${
        isLocked ? "ring-2 ring-gold/75 shadow-lg" : "hover:border-optic/60"
      } ${dimmed ? "opacity-35" : "opacity-100"}`}
    >
      <div className="flex items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-1.5">
          {isLocked && <Lock className="h-3 w-3 shrink-0 text-gold" />}
          <span className="truncate text-[13px] font-bold text-ink1">{b.label}</span>
          {b.chain_tier_label && (
            <span className="shrink-0 rounded bg-subtle px-1.5 py-0.5 text-[11px] font-semibold text-ink2">
              {b.chain_tier_label}
            </span>
          )}
        </div>
        <span className={`shrink-0 rounded border px-1.5 py-0.5 text-[10px] font-bold ${st.pill}`}>
          {b.stage_label}
        </span>
      </div>

      <div className="font-mono-num mt-2 flex flex-wrap items-center gap-x-2.5 gap-y-1 text-[11px]">
        <span className={safeNum(b.pct_chg) >= 0 ? "font-bold text-up" : "font-bold text-down"}>
          今 {fmtPct(b.pct_chg)}
        </span>
        <span className="text-ink2">
          5日 <b className={pctTone(b.cum_5d_pct)}>{fmtCoveragePct(b.cum_5d_pct)}</b>
        </span>
        {lag5 == null ? (
          <span className="rounded bg-subtle px-1.5 py-0.5 text-[10px] text-ink2">5日覆盖 —</span>
        ) : lag5 >= 1.5 ? (
          <span className="rounded bg-optic/15 px-1.5 py-0.5 text-[10px] font-bold text-optic">
            落后主线 {lag5.toFixed(1)}%
          </span>
        ) : lag5 <= -1.0 ? (
          <span className="rounded bg-up/10 px-1.5 py-0.5 text-[10px] font-semibold text-up">
            超涨主线 {Math.abs(lag5).toFixed(1)}%
          </span>
        ) : (
          <span className="rounded bg-subtle px-1.5 py-0.5 text-[10px] text-ink2">基本同步</span>
        )}
        {b.zt_count > 0 && <span className="font-bold text-gold">{b.zt_count}涨停</span>}
        <span className="text-ink2">
          净流{" "}
          <b className={pctTone(b.main_net_yi)}>
            {isFiniteNum(b.main_net_yi) ? `${b.main_net_yi > 0 ? "+" : ""}${b.main_net_yi.toFixed(1)}亿` : "—"}
          </b>
        </span>
      </div>
      {b.coverage_note && <p className="mt-1 text-[10px] text-ink2">{b.coverage_note}</p>}

      <div className="mt-2 flex items-center justify-between gap-2 border-t border-hairline/70 pt-1.5 text-[11px]">
        <span className="truncate text-ink2">{b.lens_badge || `重合 ${b.overlap_count} 股`}</span>
        <span className={`flex shrink-0 items-center gap-0.5 font-semibold ${isLocked ? "text-gold" : "text-optic"}`}>
          {isLocked ? "收起候选池" : `候选池 ${poolCount} 只`}
          <ChevronRight className="h-3 w-3" />
        </span>
      </div>
    </div>
  );
}

interface StockCardProps {
  stock: DisplayStockCard;
  inPlan: boolean;
  dimmed: boolean;
  registerNode: (id: string, el: HTMLElement | null) => void;
  onClickStock: () => void;
  onAddToPlan: () => void;
  onHover: (id: string | null, hint: string | null) => void;
}

export function DiffusionStockCard({
  stock: stk,
  inPlan,
  dimmed,
  registerNode,
  onClickStock,
  onAddToPlan,
  onHover,
}: StockCardProps) {
  const rs = roleBadgeStyle(stk.role_type);
  const cum5 = isFiniteNum(stk.cum_5d_pct) ? stk.cum_5d_pct : null;
  const volM = isFiniteNum(stk.vol_mult_5d) ? stk.vol_mult_5d : null;
  const ma5d = isFiniteNum(stk.ma5_dev_pct) ? stk.ma5_dev_pct : null;
  const cum5Text = fmtCoveragePct(cum5);
  const volText = volM != null ? `${volM.toFixed(1)}x` : "—";
  const ma5Text = fmtCoveragePct(ma5d);

  return (
    <div
      role="button"
      tabIndex={0}
      ref={(el) => registerNode(stk.cardId, el)}
      onClick={onClickStock}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          onClickStock();
        }
      }}
      onMouseEnter={() =>
        onHover(
          stk.cardId,
          `【${stk.name} ${stk.code} · ${stk.role}】今 ${fmtPct(stk.pct_chg)} / 5日 ${cum5Text} / 量比 ${volText} / 5日线 ${ma5Text} — ${stk.reason}`
        )
      }
      onMouseLeave={() => onHover(null, null)}
      className={`panel-card cursor-pointer rounded-xl px-3 py-2 transition-all hover:border-optic/70 ${
        dimmed ? "opacity-35" : "opacity-100"
      }`}
    >
      <div className="flex items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-1.5">
          <span className={`shrink-0 rounded border px-1.5 py-0.5 text-[11px] font-bold ${rs.pill}`}>
            {stk.role}
          </span>
          <span className="truncate text-[13px] font-bold text-ink1 hover:text-optic">{stk.name}</span>
          <span className="font-mono-num shrink-0 text-[10px] text-ink2">{stk.code}</span>
          {stk.boards >= 1 && (
            <span className="font-mono-num shrink-0 rounded bg-up/15 px-1 py-0.5 text-[11px] font-bold text-up">
              {stk.boards}板
            </span>
          )}
        </div>

        <button
          type="button"
          onClick={(e) => {
            e.stopPropagation();
            onAddToPlan();
          }}
          className={`flex shrink-0 items-center gap-0.5 rounded-md border px-2 py-0.5 text-[10px] font-semibold transition-colors ${
            inPlan
              ? "border-gold/50 bg-gold/15 text-gold"
              : "border-optic/40 bg-optic/10 text-optic hover:bg-optic hover:text-[var(--control-ink)]"
          }`}
        >
          {inPlan ? <Check className="h-3 w-3" /> : <Plus className="h-3 w-3" />}
          {inPlan ? "已加计划" : "+计划"}
        </button>
      </div>

      <div className="font-mono-num mt-1.5 flex flex-wrap items-center gap-x-2.5 gap-y-0.5 text-[11px]">
        <span className={safeNum(stk.pct_chg) >= 0 ? "font-bold text-up" : "font-bold text-down"}>
          今 {fmtPct(stk.pct_chg)}
        </span>
        <span
          className={
            cum5 == null || stk.role_type === "ANCHOR"
              ? "text-ink2"
              : cum5 <= 8.0
              ? "font-semibold text-optic"
              : cum5 >= 15.0
              ? "font-semibold text-up"
              : "text-ink1"
          }
        >
          5日 {cum5Text}
        </span>
        <span className={volM != null && volM >= 1.3 ? "font-semibold text-gold" : "text-ink2"}>量比 {volText}</span>
        <span className="text-ink2">5日线 {ma5Text}</span>
        <span className="text-ink2">额 {safeNum(stk.amount_yi).toFixed(1)}亿</span>
      </div>

      <div title={stk.reason} className="mt-1 flex items-center gap-1 truncate text-[11px] text-ink2">
        <TrendingUp className="h-3 w-3 shrink-0 text-ink2/70" />
        <span className="truncate">{stk.reason}</span>
      </div>
    </div>
  );
}
