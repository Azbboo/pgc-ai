"use client";

import { ArrowLeftRight, X } from "lucide-react";
import { fmtPrice } from "@/lib/formatters";
import type { RangeMeasureResult } from "./rangeMeasureCalc";
import styles from "./RangeMeasureHud.module.css";

interface Props {
  mode: boolean;
  result: RangeMeasureResult | null;
  anchorIso: string | null;
  onClear: () => void;
}

function fmtSignedPct(v: number | null): string {
  if (v === null || !Number.isFinite(v)) return "—";
  const sign = v > 0 ? "+" : "";
  return `${sign}${v.toFixed(2)}%`;
}

function fmtSignedPrice(v: number | null): string {
  if (v === null || !Number.isFinite(v)) return "—";
  const sign = v > 0 ? "+" : v < 0 ? "-" : "";
  return `${sign}¥${Math.abs(v).toFixed(2)}`;
}

export function RangeMeasureHud({ mode, result, anchorIso, onClear }: Props) {
  if (!mode && !result) return null;

  if (!result) {
    return (
      <div
        className={`${styles.hud} ${styles.prompt}`}
        role="status"
        aria-live="polite"
        data-range-hud="true"
        onDoubleClick={(e) => e.stopPropagation()}
      >
        <ArrowLeftRight size={13} className={styles.icon} aria-hidden />
        <span className={styles.hintText}>
          {anchorIso
            ? `已选起点 ${anchorIso}，再点击第二根 K 线完成测距（Esc 退出）`
            : "点击或拖拽两根 K 线测量区间涨跌与回撤（Esc 退出）"}
        </span>
        <button
          type="button"
          className={styles.close}
          onClick={onClear}
          aria-label="退出测距"
          title="退出测距 (Esc)"
        >
          <X size={13} />
        </button>
      </div>
    );
  }

  const tone =
    result.deltaPct === null ? "" : result.deltaPct >= 0 ? styles.up : styles.down;
  const dateLabel =
    result.startIso === result.endIso
      ? result.startIso
      : `${result.startIso} ~ ${result.endIso}`;
  const turnoverLabel =
    result.totalTurnoverYi === null
      ? "—"
      : `${result.totalTurnoverYi.toFixed(result.totalTurnoverYi >= 100 ? 1 : 2)}亿${result.partialTurnover ? "*" : ""}`;

  return (
    <div
      className={`${styles.hud} font-mono-num tabular-nums`}
      role="region"
      aria-label="区间测距结果"
      data-range-hud="true"
      onDoubleClick={(e) => e.stopPropagation()}
    >
      <span className={styles.span}>
        <ArrowLeftRight size={12} className={styles.icon} aria-hidden />
        <span className={styles.dates}>{dateLabel}</span>
        <span className={styles.bars}>{result.barCountLabel}</span>
      </span>

      <span className={styles.metric}>
        <span className={styles.label}>涨跌</span>
        <strong className={tone}>
          {fmtSignedPct(result.deltaPct)} ({fmtSignedPrice(result.deltaPrice)})
        </strong>
      </span>

      <span className={styles.metric}>
        <span className={styles.label}>最高/最低</span>
        <span>
          ¥{fmtPrice(result.highestHigh)}/¥{fmtPrice(result.lowestLow)}
          {result.amplitudePct !== null && (
            <span className={styles.sub}> (振幅 {result.amplitudePct.toFixed(1)}%)</span>
          )}
        </span>
      </span>

      <span className={styles.metric}>
        <span className={styles.label}>最大回撤</span>
        <strong className={result.maxDrawdownPct < 0 ? styles.down : ""}>
          {result.maxDrawdownPct.toFixed(2)}%
        </strong>
      </span>

      <span
        className={styles.metric}
        title={result.partialTurnover ? "含部分未知成交额交易日，仅统计已知成交额" : undefined}
      >
        <span className={styles.label}>累计成交</span>
        <span>{turnoverLabel}</span>
      </span>

      <button
        type="button"
        className={styles.close}
        onClick={onClear}
        aria-label="清除测距"
        title="清除测距 (Esc)"
      >
        <X size={13} />
      </button>
    </div>
  );
}
