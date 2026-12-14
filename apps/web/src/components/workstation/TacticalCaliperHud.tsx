"use client";

import { Check, X } from "lucide-react";
import { validBasis } from "@/lib/riskScenario";
import { TacticalSizingChip } from "./TacticalSizingPopover";
import { positivePrice, type TacticalMetrics, type TacticalSpec } from "./tacticalModel";
import type { useTacticalAlerts } from "./useTacticalAlerts";
import styles from "./TacticalLayer.module.css";

type Actions = ReturnType<typeof useTacticalAlerts> & {
  onDismiss: () => void;
  onSave: () => void;
  onReset: () => void;
  onQuickFill: () => void;
};

export function signedPct(value: number | null) {
  if (value === null || !Number.isFinite(value)) return "—";
  return (value < 0 ? "−" : "+") + Math.abs(value).toFixed(1) + "%";
}

function Dismiss({ onDismiss }: Pick<Actions, "onDismiss">) {
  return (
    <button type="button" onClick={onDismiss} title="切回纯裸K (T)" aria-label="纯裸K">
      <X size={13} />
    </button>
  );
}

export function TacticalCaliperHud({
  spec,
  metrics,
  onSave,
  onReset,
  onQuickFill,
  onDismiss,
  onSetAlerts,
  alertDone,
  alertBusy,
}: Actions & { spec: TacticalSpec; metrics: TacticalMetrics }) {
  const draft = spec.source === "draft";
  const { rr, rewardPct, riskPct, distPct, inEntryZone } = metrics;
  const { high, low, stop, target } = spec.levels;
  const entry = high ?? low ?? metrics.entryAnchor;
  const pair = positivePrice(entry) && positivePrice(stop) && stop < entry && entry <= 999999 &&
    Number(entry.toFixed(2)) === entry && Number(stop.toFixed(2)) === stop;
  const done = pair && alertDone?.entry === entry && alertDone.stop === stop;
  const lines = pair && positivePrice(target) && (low == null || (stop < low && low <= entry))
    ? { trig: entry, stop, target } : null;
  return (
    <div
      className={`${styles.glass} ${styles.caliper} font-mono-num tabular-nums`}
      data-source={spec.source}
      role="group"
      aria-label="战术预案"
      onDoubleClick={(event) => event.stopPropagation()}
    >
      <span className={styles.source}>{spec.sourceLabel}</span>
      <strong className={styles.ratio} data-grade={metrics.rrGrade}>
        盈亏比 {rr !== null && Number.isFinite(rr) ? rr.toFixed(2) + ":1" : "待补全"}
      </strong>
      <span className={styles.telemetry}>
        {inEntryZone ? (
          <span className={styles.inside}>在区间内</span>
        ) : (
          <span>
            {spec.source === "position" ? "距成本" : "距入场"} {signedPct(distPct)}
          </span>
        )}
        <span className="text-up">空间 {signedPct(rewardPct)}</span>
        <span className="text-down">风险 {signedPct(riskPct === null ? null : -riskPct)}</span>
      </span>
      {lines && validBasis(lines) && <TacticalSizingChip lines={lines} />}
      <span className={styles.actions}>
        {pair && (
          <button
            type="button"
            disabled={alertBusy || done}
            className={styles.primary}
            title={"入场 " + entry.toFixed(2) + " · 防守 " + stop.toFixed(2)}
            onClick={() => void onSetAlerts(entry, stop)}
          >
            {done && <Check size={12} />}
            {alertBusy ? "设置中…" : done ? "已设提醒" : "设提醒"}
          </button>
        )}
        {draft ? (
          <>
            <button type="button" className={styles.primary} onClick={onSave}>
              保存为计划
            </button>
            <button type="button" onClick={onReset}>
              重置
            </button>
          </>
        ) : (
          <button type="button" className={styles.primary} onClick={onQuickFill}>
            速记
          </button>
        )}
        <Dismiss onDismiss={onDismiss} />
      </span>
    </div>
  );
}

export function TacticalQfqHint({ onSwitch, onDismiss }: { onSwitch: () => void; onDismiss: () => void }) {
  return (
    <div className={`${styles.glass} ${styles.hint}`} onDoubleClick={(event) => event.stopPropagation()}>
      <button type="button" className={styles.primary} onClick={onSwitch}>
        有战术预案 · 切不复权显图
      </button>
      <Dismiss onDismiss={onDismiss} />
    </div>
  );
}
