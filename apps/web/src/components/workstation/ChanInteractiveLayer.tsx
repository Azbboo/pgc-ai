"use client";

import { useState } from "react";
import type { ChanHit } from "./chanCanvas";
import { useChanChartOverlay, type ChanLayerProps } from "./useChanChartOverlay";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { useChanOverlayStore } from "@/stores/chanOverlayStore";
import styles from "./ChanOverlay.module.css";

export function ChanSignalButtons({ hits, activate, active }: { hits: ChanHit[]; active?: string; activate: (id?: string) => void }) {
  const [selected, setSelected] = useState<string>();
  const hit = hits.find(h => h.signal.signal_id === active);
  const s = hit?.signal;
  function highlight(id?: string) {
    activate(id ?? selected);
  }
  function close() {
    activate();
    setSelected(undefined);
  }
  return <>
    {hits.map(({ signal, x, y, width }) => (
      <button key={signal.signal_id} type="button" aria-label={signal.label_cn + " · " + signal.anchor_date}
        aria-expanded={s === signal} className={styles.signal} data-side={signal.side}
        style={{ left: x, top: y, width }}
        onMouseEnter={() => highlight(signal.signal_id)} onMouseLeave={() => highlight()}
        onFocus={() => highlight(signal.signal_id)} onBlur={close}
        onKeyDown={e => { if (e.key === "Escape") close(); }}
        onClick={e => {
          e.stopPropagation();
          if (selected === signal.signal_id) close();
          else { setSelected(signal.signal_id); highlight(signal.signal_id); }
        }}>
        {signal.label_cn}
      </button>
    ))}
    {s && hit && <div role="status" className={styles.detail}
      style={{ left: `clamp(4px, ${hit.x - 100}px, var(--plot-width, 100%) - 234px)`,
        top: hit.y > 155 ? "max(38px, 10%)" : "min(50%, max(118px, 73% - 114px))" }}>
      <strong>{s.label_cn} · 已确认</strong>
      <div>确认日 {s.confirmed_date}　锚定价 {s.price.toFixed(2)}</div>
      <p>{s.reason_cn}</p>
      <strong>失效位 · {s.invalidation_cn}</strong>
    </div>}
  </>;
}

export function ChanInteractiveLayer(props: ChanLayerProps) {
  const [active, setActive] = useState<string>();
  const { canvas, hits, match, note, retry, important } = useChanChartOverlay(props, active);
  return <>
    <canvas aria-label="缠论结构" ref={canvas} className={styles.canvas} hidden={!match} />
    <ChanSignalButtons hits={hits} active={active} activate={setActive} />
    {note && <span className={styles.note} title={note} data-important={important} role="status">{note}
      {retry && <button type="button" onClick={retry}>重试</button>}
    </span>}
  </>;
}

export function ChanPeriodAdjustHint() {
  const enabled = useTerminalStore(s => s.showChan);
  const symbol = useTerminalStore(s => s.activeSymbol);
  const period = useTerminalStore(s => s.klinePeriod);
  const adjust = useTerminalStore(s => s.klineAdjustMode);
  const ai = useChanOverlayStore(s => s.aiChanContext);
  const [dismissed, dismiss] = useState("");
  const minute = period === "intraday";
  const changed = ai && ai.symbol === symbol && (ai.period !== period || ai.adjustMode !== adjust);
  const key = [symbol, period, adjust, ai?.period, ai?.adjustMode].join("-");
  if (!enabled || (!minute && !changed) || dismissed === key) return null;
  const unit = ai?.period === "month" ? "月" : ai?.period === "week" ? "周" : "日";
  const basis = ai?.adjustMode === "none" ? "不复权" : "前复权";
  return <div className={styles.hint}>
    <span>{minute ? "分时图暂不标注缠论结构" : `参谋按${unit}线 · ${basis}研判`}</span>
    <button type="button" onClick={() => {
      const desk = useTerminalStore.getState();
      if (minute) desk.setKlinePeriod("day");
      else if (ai) {
        desk.setKlinePeriod(ai.period);
        desk.setKlineAdjustMode(ai.adjustMode);
      }
    }}>{minute ? "切至日K查看" : ai?.period !== period ? `切至${unit}K对齐` : `切换${basis}对齐`}</button>
    <button type="button" aria-label="关闭缠论提示" onClick={() => dismiss(key)}>×</button>
  </div>;
}
