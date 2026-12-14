"use client";

import { X } from "lucide-react";
import type { TacticalMetrics, TacticalSpec } from "./tacticalModel";
import styles from "./TacticalLayer.module.css";

type Actions = {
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
}: Actions & { spec: TacticalSpec; metrics: TacticalMetrics }) {
  const draft = spec.source === "draft";
  const { rr, rewardPct, riskPct, distPct, inEntryZone } = metrics;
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
      <span className={styles.actions}>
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
