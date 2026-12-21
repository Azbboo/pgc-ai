"use client";

import { useMemo, useState, type ReactNode } from "react";
import { ArrowUpRight, ChevronDown, Crosshair, RefreshCw } from "lucide-react";
import { EmptyState } from "@/components/shared/EmptyState";
import { InfoTip } from "@/components/shared/InfoTip";
import { fmtPct } from "@/lib/formatters";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { useChartQuote } from "./useChartQuote";
import { copilotReading, type Reading } from "./copilotReading";
import { PulseOrb } from "@/components/shared/CopilotPulse";
import { copilotPrompts, tacticalQuestion } from "./copilotPrompts";
import styles from "./CopilotConversation.module.css";

export { CopilotSpark } from "@/components/shared/CopilotPulse";

interface PromptsProps {
  name: string;
  disabled: boolean;
  onAsk: (question: string) => void;
}

export function CopilotPrompts({ name, disabled, onAsk, reading }: PromptsProps & { reading?: Reading | null }) {
  const [rotate, setRotate] = useState(false);
  return (
    <div className={styles.prompts} role="group" aria-label="向副驾驶追问">
      <button type="button" className={styles.tactical} disabled={disabled} onClick={() => onAsk(tacticalQuestion(name))}>
        <Crosshair size={15} />给出入场与防守点位 · 可一键落图 ↗
      </button>
      <div className={styles.promptHeader}>
        <span>问副驾驶</span>
        <button type="button" onClick={() => setRotate(!rotate)}><RefreshCw size={12} />换一组</button>
      </div>
      {copilotPrompts(reading, rotate).map((question) => (
        <button key={question} type="button" disabled={disabled} className={styles.capsule}
          onClick={() => onAsk(name + "，" + question)}>
          {question}<ArrowUpRight size={13} />
        </button>
      ))}
    </div>
  );
}

export function FollowUpPrompts({ symbol, ...props }: PromptsProps & { symbol: string }) {
  const range = useTerminalStore((s) => s.klineRange);
  const { data } = useChartQuote(symbol, "day", range);
  return <CopilotPrompts {...props} reading={copilotReading(symbol, data)} />;
}

function finite(n: number | null | undefined): n is number {
  return n != null && Number.isFinite(n);
}

function rangePosition(d: Reading) {
  if (!finite(d.low) || !finite(d.high) || d.high <= d.low) return null;
  if (!finite(d.day.c) || d.day.c < d.low || d.day.c > d.high) return null;
  return finite(d.position) && d.position >= 0 && d.position <= 100 ? d.position : null;
}

function Telemetry({ data: d, direction }: { data: Reading; direction: number | null }) {
  const position = rangePosition(d);
  const extreme = position != null && (position >= 80 || position <= 20);
  const change = finite(d.amountChange) ? d.amountChange : null;
  return (
    <dl className={styles.telemetry}>
      <div>
        <dt>{d.span ? `${d.span}日偏离` : "当日涨跌"}</dt>
        <dd className="font-mono-num" style={{ color: direction ? "var(--bias)" : undefined }}>
          {direction == null ? "—" : fmtPct(direction)}
        </dd>
      </div>
      <div>
        <dt>{change == null ? "成交额" : "量能变化"}</dt>
        <dd className="font-mono-num">
          {change != null ? fmtPct(change, 1) : finite(d.amount) ? `${d.amount.toFixed(2)}亿` : "—"}
        </dd>
      </div>
      <div>
        <dt>{d.count}日分位</dt>
        <dd className={extreme ? "font-mono-num text-gold" : "font-mono-num"}>
          {position == null ? "—" : `${Math.round(position)}%`}
        </dd>
      </div>
    </dl>
  );
}

function PriceRange({ data: d, price, position }: { data: Reading; price: string; position: number }) {
  const [showLines, setShowLines] = useState(false);
  const marks = [
    { days: 5, value: d.ma5, color: "rgb(var(--control-rgb))" },
    { days: 20, value: d.ma20, color: "var(--gold)" },
  ].flatMap(({ days, value, color }) => {
    if (!finite(value) || value < d.low || value > d.high || d.high <= d.low) return [];
    const left = ((value - d.low) / (d.high - d.low)) * 100;
    if (!finite(left) || left < 0 || left > 100) return [];
    return [{ days, color, value, left: left + "%", title: `${days}日线 ${value.toFixed(2)}` }];
  });
  const expanded = marks.length > 0 && showLines;
  return (
    <section className={styles.range} aria-label="日线价格区间">
      <div className={styles.rangeTrack}
        role="meter"
        aria-label={price + "在区间内的位置"}
        aria-valuemin={d.low}
        aria-valuemax={d.high}
        aria-valuenow={d.day.c}
      >
        <span className={styles.rangeFill} style={{ width: position + "%" }} />
        {marks.map(({ days, color, left, title }) => (
          <span key={days} className={styles.rangeMark} data-days={days} style={{ left, color }} title={title} />
        ))}
        <span className={styles.rangeNeedle} style={{ left: position + "%" }} />
      </div>
      <div className={`${styles.rangeScale} font-mono-num`}>
        {!expanded && <span>低 {d.low.toFixed(2)}</span>}
        {marks.length > 0 && (
          <button type="button" aria-label="切换查看均线价格" aria-pressed={expanded} onClick={() => setShowLines(!expanded)}>
            {marks.map(({ days, color, value, title }) => (
              <span key={days} style={{ color }} title={title}>
                {days}日{expanded && " " + value.toFixed(2)}
              </span>
            ))}
          </button>
        )}
        {!expanded && <span>高 {d.high.toFixed(2)}</span>}
      </div>
    </section>
  );
}

function DailyFigures({ data: d }: { data: Reading }) {
  const price = (value: number | null) => finite(value) ? value.toFixed(2) : "—";
  const change = (value: number | null) => finite(value) ? fmtPct(value) : "—";
  const amount = (value: number | null) => finite(value) ? value.toFixed(2) + "亿" : "—";
  const position = rangePosition(d);
  const figures = [
    [d.closed ? "收盘价" : "快照价", price(d.day.c)],
    ["涨跌幅", change(d.change)], ["开盘涨幅", change(d.gap)],
    ["5日线", price(d.ma5)], ["10日线", price(d.ma10)], ["20日线", price(d.ma20)],
    ["成交额", amount(d.amount)], ["前5日均额", amount(d.priorAmount)], ["较均额", change(d.amountToMean)],
    ["昨收", price(d.day.prev)], ["距高点", price(position != null ? d.high - d.day.c : null)],
    ["距低点", price(position != null ? d.day.c - d.low : null)],
  ];
  return (
    <div className="grid grid-cols-3 gap-2 pb-3 text-ink2">
      {figures.map(([label, value]) => (
        <div key={label} className="min-w-0 break-words">
          {label}
          {label === "昨收" && d.differentBasis && (
            <InfoTip label="昨收口径说明" content="昨收与前一根日线收盘价不同，涨跌幅按行情昨收计算。" />
          )}
          <span className="font-mono-num block text-xs text-ink1">{value}</span>
        </div>
      ))}
    </div>
  );
}

export function CopilotStart({
  symbol,
  renderHistory,
  ...props
}: PromptsProps & {
  symbol: string;
  renderHistory?: (reading: Reading) => ReactNode;
}) {
  const range = useTerminalStore((s) => s.klineRange);
  const { data, failed, busy, reload } = useChartQuote(symbol, "day", range);
  const reading = useMemo(() => copilotReading(symbol, data), [symbol, data]);
  const position = reading ? rangePosition(reading) : null;
  const extreme = position != null && (position >= 80 || position <= 20);
  const date = reading?.day.iso;
  const code = symbol.split(".")[0];
  const name = (data?.symbol === symbol && data?.name) || props.name;
  const direction = finite(reading?.offset) ? reading.offset : finite(reading?.change) ? reading.change : null;
  const bias = (direction ?? 0) > 0 ? "up" : (direction ?? 0) < 0 ? "down" : "flat";
  return (
    <>
      <div className={styles.summary}>
        <header className={styles.reading} data-bias={bias}>
          <div className="flex items-center gap-2">
            <PulseOrb busy={busy || props.disabled} extreme={extreme} />
            <div className="min-w-0 flex-1">
              <div className={styles.readingMeta}>
                <span>{reading?.closed ? "收盘解读" : reading ? "盘中观察" : "日线解读"}</span>
                <span className="truncate" title={name}>{name !== code && name !== symbol && name}</span>
                <span className="font-mono-num">{code}</span>
                {date && <time className="font-mono-num ml-auto" dateTime={date}>{date.replaceAll("-", ".")}</time>}
              </div>
              {(reading || busy) && <h2>{reading?.headline ?? "正在读取日线…"}</h2>}
            </div>
          </div>
          {reading && <Telemetry data={reading} direction={direction} />}
          {reading && position != null && (
            <PriceRange data={reading} price={reading.closed ? "收盘价" : "快照价"} position={position} />
          )}
        </header>
        {failed && reading && (
          <p role="status" className={styles.warning}>
            更新失败，沿用上次日线
          </p>
        )}
        {reading ? (
          <>
            <details className={styles.drawer}>
              <summary>
                查看日线结构拆解 <ChevronDown size={13} />
                <span className="ml-auto text-ink2">{reading.source} · {reading.adjustment}</span>
              </summary>
              <DailyFigures data={reading} />
            </details>
          </>
        ) : (
          !busy && <EmptyState title="暂无有效日线数据" action={
            <button className="desk-button" type="button" onClick={() => reload.current()}>重新读取</button>
          } />
        )}
        <CopilotPrompts {...props} name={name || code} disabled={props.disabled || (busy && !reading)} reading={reading} />
        {reading && renderHistory?.(reading)}
      </div>
    </>
  );
}
