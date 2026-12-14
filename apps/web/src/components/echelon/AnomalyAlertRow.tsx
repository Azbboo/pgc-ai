"use client";

import type { MouseEvent, ReactNode } from "react";
import { ChevronDown, X } from "lucide-react";
import { fmtPct, fmtPrice, safeDiv, safeNum } from "@/lib/formatters";
import { validTicker } from "@/lib/routes";
import type { SafetySpaceDayCell, SafetySpaceStockRow as Stock, SafetyUrgencyLevel } from "@/types/theme";
import { bottleneckLabel } from "./SafetySpaceToolbar";
import css from "./AnomalyAlert.module.css";

const levels: Record<SafetyUrgencyLevel, string> = {
  CRITICAL_SEVERE: "明日触严重异动",
  IMMINENT_3D: "明日易触3日异动",
  WATCH_CONTROL: "临近压线控异动",
  SAFE: "红线余量足",
};

export type HoverCell = { name: string; cell: SafetySpaceDayCell } | null;
type Hover = (cell: HoverCell) => void;

export function SafetyTile({ name, cell, hover, compact }: {
  name: string; cell: SafetySpaceDayCell; hover: Hover; compact?: boolean;
}) {
  const release = cell.window_released && cell.rolled_off_date
    ? "滚出 " + cell.rolled_off_date + "（收 ¥" + fmtPrice(cell.rolled_off_close) + "）释放空间" : "";
  const title = [
    name + " " + cell.label + " " + (cell.trade_date || cell.mmdd || ""),
    "模拟涨幅 " + fmtPct(cell.pct_chg) + " · 上限价 ¥" + fmtPrice(cell.safe_cap_price),
    "触线价 ¥" + fmtPrice(cell.trigger_price) + " (" + fmtPct(cell.trigger_pct) + ")",
    bottleneckLabel(cell.bottleneck), release,
  ].filter(Boolean).join("\n");
  return (
    <div data-status={cell.status} className={css.tile} title={title}
      onMouseEnter={() => hover({ name, cell })} onMouseLeave={() => hover(null)}>
      {compact && <span>{cell.label}</span>}
      {fmtPct(cell.pct_chg)}
      {cell.window_released && <i aria-label="旧低价滚出窗口，空间重新打开" />}
    </div>
  );
}

function Proximity({ fraction, severe }: { fraction: number; severe?: boolean }) {
  const width = Math.min(100, Math.max(0, safeNum(fraction) * 100));
  return (
    <div className={css.track} aria-hidden>
      <i style={{ width: width + "%", background: severe ? "var(--purple)" : "var(--gold)" }} />
    </div>
  );
}

function Ordinary({ row }: { row: Stock }) {
  const threshold = safeNum(row.ord_3d_threshold_pct);
  const valid = safeNum(row.ord_t1_trigger_price) > 0 && Number.isFinite(row.ord_t1_trigger_pct);
  return (
    <td className={css.reading} data-hot={row.ord_triggers_on_limit_up}>
      <small className={css.mobileLabel}>3日常规异动</small>
      <span>近2日偏离 <b>{fmtPct(row.dev_2d_pct, 1)}</b> / {threshold > 0 ? fmtPct(threshold, 0) : "—"}</span>
      <Proximity fraction={threshold > 0 ? safeDiv(safeNum(row.dev_2d_pct), threshold) : 0} />
      <strong>{valid
        ? "明日 " + fmtPct(row.ord_t1_trigger_pct) + " (¥" + fmtPrice(row.ord_t1_trigger_price) + ") 触发"
        : "明日触发价待核"}</strong>
    </td>
  );
}

function Severe({ row }: { row: Stock }) {
  const valid = safeNum(row.t1_safe_cap_price) > 0 && Number.isFinite(row.t1_max_safe_pct);
  return (
    <td className={css.reading} data-hot={row.severe_triggers_on_limit_up}>
      <small className={css.mobileLabel}>10日/30日严重异动</small>
      <span>10日偏离 <b>{fmtPct(row.dev_10d_pct, 1)}</b> · 30日 <b>{fmtPct(row.dev_30d_pct, 1)}</b></span>
      <Proximity severe fraction={Math.max(safeNum(row.dev_10d_pct) / 100, safeNum(row.dev_30d_pct) / 200)} />
      <strong>{row.severe_triggers_on_limit_up
        ? "涨停即触 · " + (valid
          ? "压线 ≤" + fmtPct(row.t1_max_safe_pct) + " (¥" + fmtPrice(row.t1_safe_cap_price) + ")" : "压线价待核")
        : Number.isFinite(row.room_to_trigger_pct) ? "距红线余 " + fmtPct(row.room_to_trigger_pct, 1) : "红线余量待核"}
      </strong>
    </td>
  );
}

type Props = {
  row: Stock;
  expanded: boolean;
  toggle: () => void;
  unpin: () => void;
  preview: () => void;
  onContextMenu: (event: MouseEvent) => void;
  tactical?: (symbol: string) => void;
  busy: boolean;
  hover: Hover;
  children?: ReactNode;
};

export function AnomalyAlertRow({ row, expanded, toggle, unpin, preview, onContextMenu, tactical, busy, hover, children }: Props) {
  const level = row.urgency_level;
  // A severe warning can also mean frequent ordinary anomalies or low remaining headroom.
  const label = level === "CRITICAL_SEVERE" && !row.severe_triggers_on_limit_up
    ? "临近严重异动" : (level && levels[level]) || "异动待核";
  const pct = safeNum(row.pct_chg);
  const code = row.code || row.symbol.split(".")[0];
  return (
    <>
      <tr className={css.row} data-level={level} data-expanded={expanded} onClick={toggle} onContextMenu={onContextMenu}>
        <td className={css.stock}>
          <div>
            <strong data-preview-symbol={row.symbol} data-stock-name={row.name}>{row.name}</strong>
            <span>{code}</span>
            {row.boards > 0 && <b className={css.boards}>{row.boards}板</b>}
            {row.is_pinned && <button title="取消置顶对比" aria-label={"取消置顶 " + row.name}
              onClick={(e) => { e.stopPropagation(); unpin(); }}><X size={14} /></button>}
          </div>
          <div>
            <span>{row.board_label}</span><b>¥{fmtPrice(row.close)}</b>
            <b className={pct > 0 ? css.up : pct < 0 ? css.down : ""}>{fmtPct(row.pct_chg)}</b>
          </div>
        </td>
        <td className={css.reason}>
          <strong>{label}</strong>
          <p title={row.urgency_reason}>{row.urgency_reason || "暂缺判断依据"}</p>
        </td>
        <Ordinary row={row} />
        <Severe row={row} />
        <td className={css.actions}>
          <button onClick={(e) => { e.stopPropagation(); preview(); }}>看图</button>
          {tactical && validTicker(row.symbol, "CN_A") && (
            <button disabled={busy} aria-busy={busy} onClick={(e) => { e.stopPropagation(); return tactical(row.symbol); }}>
              {busy ? "核对中" : "推演"}
            </button>
          )}
          <button aria-expanded={expanded} onClick={(e) => { e.stopPropagation(); toggle(); }}>
            10日沙盘 <ChevronDown size={13} />
          </button>
        </td>
      </tr>
      {expanded && (
        <tr className={css.detail}>
          <td colSpan={5}>
            <div className={css.drawer}>
              <div className={css.strip} aria-label="未来十日安全空间">
                {(row.days ?? []).map((cell) => (
                  <SafetyTile key={cell.day_idx} cell={cell} name={row.name} hover={hover} compact />
                ))}
                <strong>T+10累计可涨 <b>{fmtPct(row.cum_10d_pct)}</b></strong>
              </div>
              {children}
            </div>
          </td>
        </tr>
      )}
    </>
  );
}
