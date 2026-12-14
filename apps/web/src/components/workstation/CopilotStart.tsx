"use client";

import { useMemo, useState, type ReactNode } from "react";
import { Activity, ArrowUpRight, ChartSpline, ChevronDown, Crosshair, Info, RefreshCw, ScanLine } from "lucide-react";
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

function NumberText({ n, signed = false }: { n: number; signed?: boolean }) {
  if (!finite(n)) return <b>—</b>;
  const tone = n > 0 ? "var(--up)" : "var(--down)";
  const color = !signed || n === 0 ? undefined : `color-mix(in srgb, ${tone} var(--direction-tone), var(--ink-1))`;
  return <b style={{ color }}>{signed ? fmtPct(n) : n.toFixed(2)}</b>;
}

function AmountChange({ value }: { value: number }) {
  if (value === 0) return <>持平</>;
  return (
    <>
      {value > 0 ? "增加" : "减少"} <b>{Math.abs(value).toFixed(1)}%</b>
    </>
  );
}

function More({ children }: { children: ReactNode }) {
  return <div className={styles.more}>{children}</div>;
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
    <div className={styles.range}>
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
    </div>
  );
}

function Notes({ data: d }: { data: Reading }) {
  const [basis, setBasis] = useState(false);
  const price = d.closed ? "收盘价" : "快照价";
  const position = rangePosition(d);
  return (
    <div className={styles.notes}>
      <section>
        <h3>
          <ChartSpline aria-hidden="true" />
          走势结构
        </h3>
        <p>
          {finite(d.line) && finite(d.offset) ? (
            <>
              {price}在 <b>{d.span}</b> 日均线 <NumberText n={d.line} /> {d.above}
              {d.offset !== 0 && (
                <>
                  ，偏离 <NumberText n={d.offset} signed />
                </>
              )}
              。
            </>
          ) : (
            <>
              只有 <b>{d.count}</b> 根有效日线，暂不足以计算 <b>5</b> 日均线。
            </>
          )}
          {finite(d.ma5) && finite(d.last5) && (
            <>
              短期均线{d.ma5.toFixed(2) === d.last5.toFixed(2) ? "持平" : d.ma5 > d.last5 ? "向上" : "向下"}，
              <b>5</b> 日均线为 <NumberText n={d.ma5} />。
            </>
          )}
        </p>
        <More>
          {finite(d.ma5) ? (
            <>
              已知均线
              {([d.ma5, d.ma10, d.ma20] as const).map(
                (v, i) =>
                  finite(v) && (
                    <span key={i}>
                      {" "}
                      <b>{[5, 10, 20][i]}</b> 日 <NumberText n={v} />{" "}
                    </span>
                  )
              )}
              。
              {finite(d.ma20) &&
                finite(d.ma10) &&
                (d.ma5 > d.ma10 && d.ma10 > d.ma20
                  ? "短均线依次高于长均线。"
                  : d.ma5 < d.ma10 && d.ma10 < d.ma20
                    ? "短均线依次低于长均线。"
                    : "短中期均线交错。")}
            </>
          ) : (
            <>
              还需要 <b>{5 - d.count}</b> 根有效日线才能比较短期均价。
            </>
          )}
        </More>
      </section>
      <section>
        <h3>
          <Activity aria-hidden="true" />
          量价关系
        </h3>
        <p>
          {finite(d.amount) ? (
            <>
              {d.closed ? "全天" : "快照累计"}成交 <NumberText n={d.amount} /> 亿
              {finite(d.amountChange) && (
                <>
                  ，较前一日
                  <AmountChange value={d.amountChange} />
                </>
              )}
              。
            </>
          ) : (
            <>缺少有效成交额，暂不判断放量或缩量。</>
          )}
          {d.closed ? "收于" : "报"} <NumberText n={d.day.c} /> 元
          {finite(d.change) && <>，较昨收 {d.change === 0 ? "持平" : <NumberText signed n={d.change} />}</>}
          。
          {d.differentBasis && (
            <button
              className={styles.info}
              type="button"
              aria-label="昨收口径说明"
              aria-expanded={basis}
              title="昨收与前一根日线收盘价不同"
              onClick={() => setBasis(!basis)}
            >
              <Info size={13} />
            </button>
          )}
        </p>
        {basis && d.differentBasis && (
          <More>
            行情昨收 <NumberText n={d.day.prev} /> 元，与前一根日线收盘价不同。涨跌幅按行情昨收计算。
          </More>
        )}
        <More>
          {!d.closed ? (
            "这根日线尚未确认收盘，暂不与全天成交额比较。"
          ) : finite(d.amountToMean) && finite(d.priorAmount) ? (
            <>
              此前 <b>5</b> 日平均成交 <NumberText n={d.priorAmount} /> 亿， 本日较均值
              <AmountChange value={d.amountToMean} />。
            </>
          ) : (
            "需要本日和此前五个交易日的有效成交额才能比较。"
          )}
          {finite(d.gap) && (
            <>
              开盘较昨收 <NumberText signed n={d.gap} />。
            </>
          )}
        </More>
      </section>
      <section>
        <h3>
          <ScanLine aria-hidden="true" />
          波动区间
        </h3>
        <p>
          {finite(d.low) && d.low === d.high ? (
            <>
              近 <b>{d.count}</b> 日最高价和最低价相同，均为 <NumberText n={d.low} /> 元。
            </>
          ) : position != null ? (
            <>
              近 <b>{d.count}</b> 日股价在 <NumberText n={d.low} /> 至 <NumberText n={d.high} /> 元之间波动，
              {price}位于区间{position > 66.67 ? "上部" : position < 33.33 ? "下部" : "中部"}。
            </>
          ) : (
            "暂缺有效的价格区间。"
          )}
        </p>
        {position != null && (
          <More>
            {price} <NumberText n={d.day.c} /> 元，距区间最高价 <NumberText n={d.high - d.day.c} /> 元，
            距最低价 <NumberText n={d.day.c - d.low} /> 元。
          </More>
        )}
      </section>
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
          <div className="flex items-center gap-2.5">
            <PulseOrb busy={busy || props.disabled} extreme={extreme} />
            <div className="min-w-0 flex-1">
              <div className={styles.readingMeta}>
                <span>{reading?.closed ? "收盘解读" : reading ? "盘中观察" : "日线解读"}</span>
                <span className="truncate" title={name}>{name !== code && name !== symbol && name}</span>
                <span className="font-mono-num">{code}</span>
                {date && <time className="font-mono-num ml-auto" dateTime={date}>{date.replaceAll("-", ".")}</time>}
              </div>
              <h2>{reading?.headline ?? (busy ? "正在读取日线…" : "暂时没有可用的日线")}</h2>
            </div>
          </div>
          {reading && <Telemetry data={reading} direction={direction} />}
          {reading && position != null && (
            <PriceRange data={reading} price={reading.closed ? "收盘价" : "快照价"} position={position} />
          )}
        </header>
        {failed && reading && (
          <p role="status" className={styles.warning}>
            更新未成功，以下沿用上次读取的日线。
          </p>
        )}
        {reading ? (
          <>
            <details className={styles.drawer}>
              <summary>
                查看日线结构拆解 <ChevronDown size={13} />
                <span className="ml-auto text-ink2">{reading.source} · {reading.adjustment}</span>
              </summary>
              <Notes data={reading} />
            </details>
          </>
        ) : (
          !busy && (
            <div className={styles.blank}>
              <p>读取到这只股票的有效日线后，这里会显示均线走势、成交额变化和区间位置。</p>
              <button type="button" onClick={() => reload.current()}>
                重新读取
              </button>
            </div>
          )
        )}
        <CopilotPrompts {...props} name={name || code} disabled={props.disabled || (busy && !reading)} reading={reading} />
        {reading && renderHistory?.(reading)}
      </div>
    </>
  );
}
