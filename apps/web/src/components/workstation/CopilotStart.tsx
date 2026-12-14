"use client";

import { useEffect, useId, useMemo, useRef, useState, type ReactNode } from "react";
import { Activity, ArrowUpRight, ChartSpline, Info, RefreshCw, ScanLine, Sparkles } from "lucide-react";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { useChartQuote } from "./useChartQuote";
import { copilotReading, type Reading } from "./copilotReading";
import styles from "./CopilotConversation.module.css";

const LOCAL = ["量价怎么看", "均线走势", "区间位置"];
const PROMPTS = [
  [
    ["看多风险", "有哪些证据能推翻看多判断？"],
    ["筹码变化", "筹码分布和量价有何变化？"],
    ["止损参考", "止损位可以参考哪里？"],
  ],
  [
    ["板块强弱", "近期走势比所属板块强吗？"],
    ["成交量", "成交量能否支撑当前走势？"],
    ["支撑压力", "哪些价位有支撑或压力？"],
  ],
];

export function CopilotSpark({ size = 18 }: { size?: number }) {
  return (
    <svg aria-hidden width={size} height={size} viewBox="0 0 32 32" fill="currentColor">
      <path d="M15 1q1-2 2 0c3 10 4 11 14 14q2 1 0 2c-10 3-11 4-14 14q-1 2-2 0C12 21 11 20 1 17q-2-1 0-2C11 12 12 11 15 1Z" />
    </svg>
  );
}

function Ribbon() {
  const gradient = useId();
  return (
    <svg aria-hidden className={styles.ribbon} viewBox="0 0 220 114" preserveAspectRatio="none">
      <defs>
        <linearGradient id={gradient} x1="0" y1=".6" x2="1" y2=".3">
          <stop stopColor="#6989ff" stopOpacity="0" />
          <stop offset=".48" stopColor="#7ba6ff" />
          <stop offset=".78" stopColor="#9e8bff" />
          <stop offset="1" stopColor="#7863ee" />
        </linearGradient>
      </defs>
      {Array.from({ length: 31 }, (_, i) => (
        <path
          key={i}
          stroke={`url(#${gradient})`}
          opacity={0.22 + (0.38 * i) / 31}
          strokeWidth=".77"
          fill="none"
          d={`M-5 ${83 - i * 0.63} C54 ${134 - i * 3} 88 ${29 + i * 3.9} 138 ${41 + i * 1.42} S182 ${120 - 4.25 * i} 233 ${26 + i * 2.44}`}
        />
      ))}
    </svg>
  );
}

interface PromptsProps {
  name: string;
  disabled: boolean;
  onAsk: (question: string) => void;
  onInspect?: (index: number | null) => void;
  expanded?: number | null;
}

export function CopilotPrompts({ name, disabled, onAsk, onInspect, expanded }: PromptsProps) {
  const [group, setGroup] = useState(0);
  const local = !!onInspect && group === 0;
  const questions = PROMPTS[onInspect ? Math.max(0, group - 1) : group];
  return (
    <div className={styles.prompts} role="group" aria-label={local ? "展开日线解读" : "向副驾驶追问"}>
      {(local ? LOCAL : questions.map((q) => q[0])).map((title, i) => (
        <button
          key={title}
          type="button"
          disabled={disabled}
          aria-pressed={local ? expanded === i : undefined}
          title={local ? "展开日线解读" : "向副驾驶提问 · " + questions[i][1]}
          onClick={() => (local ? onInspect(expanded === i ? null : i) : onAsk(name + questions[i][1]))}
        >
          {title}
          <ArrowUpRight size={12} />
        </button>
      ))}
      <button
        type="button"
        title="换一组"
        aria-label="换一组"
        onClick={() => {
          onInspect?.(null);
          setGroup((group + 1) % (PROMPTS.length + Number(!!onInspect)));
        }}
      >
        <RefreshCw size={13} />
      </button>
    </div>
  );
}

function NumberText({ n, signed = false }: { n: number; signed?: boolean }) {
  const color = !signed || n === 0 ? undefined : n > 0 ? "var(--up)" : "var(--down)";
  return (
    <b style={{ color }}>
      {signed && n > 0 ? "+" : ""}
      {n.toFixed(2)}
      {signed && "%"}
    </b>
  );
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
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    ref.current?.scrollIntoView({ block: "nearest" });
  }, []);
  return (
    <div className={styles.more} ref={ref}>
      {children}
    </div>
  );
}

function Notes({ data: d, expanded }: { data: Reading; expanded: number | null }) {
  const [basis, setBasis] = useState(false);
  const price = d.closed ? "收盘价" : "快照价";
  return (
    <div className={styles.notes}>
      <section>
        <h3>
          <ChartSpline />
          走势结构
        </h3>
        <p>
          {d.line && d.offset !== null ? (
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
          {d.ma5 && d.last5 && (
            <>
              短期均线{d.ma5.toFixed(2) === d.last5.toFixed(2) ? "持平" : d.ma5 > d.last5 ? "向上" : "向下"}，
              <b>5</b> 日均线为 <NumberText n={d.ma5} />。
            </>
          )}
        </p>
        {expanded === 1 && (
          <More>
            {d.ma5 ? (
              <>
                已知均线
                {([d.ma5, d.ma10, d.ma20] as const).map(
                  (v, i) =>
                    v && (
                      <span key={i}>
                        {" "}
                        <b>{[5, 10, 20][i]}</b> 日 <NumberText n={v} />{" "}
                      </span>
                    )
                )}
                。
                {d.ma20 &&
                  d.ma10 &&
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
        )}
      </section>
      <section>
        <h3>
          <Activity />
          量价关系
        </h3>
        <p>
          {d.amount ? (
            <>
              {d.closed ? "全天" : "快照累计"}成交 <NumberText n={d.amount} /> 亿
              {d.amountChange !== null && (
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
          {d.change !== null && <>，较昨收 {d.change === 0 ? "持平" : <NumberText signed n={d.change} />}</>}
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
        {expanded === 0 && (
          <More>
            {!d.closed ? (
              "这根日线尚未确认收盘，暂不与全天成交额比较。"
            ) : d.amountToMean !== null && d.priorAmount ? (
              <>
                此前 <b>5</b> 日平均成交 <NumberText n={d.priorAmount} /> 亿， 本日较均值
                <AmountChange value={d.amountToMean} />。
              </>
            ) : (
              "需要本日和此前五个交易日的有效成交额才能比较。"
            )}
            {d.gap !== null && (
              <>
                开盘较昨收 <NumberText signed n={d.gap} />。
              </>
            )}
          </More>
        )}
      </section>
      <section>
        <h3>
          <ScanLine />
          波动区间
        </h3>
        <p>
          {d.position === null ? (
            <>
              近 <b>{d.count}</b> 日最高价和最低价相同，均为 <NumberText n={d.low} /> 元。
            </>
          ) : (
            <>
              近 <b>{d.count}</b> 日股价在 <NumberText n={d.low} /> 至 <NumberText n={d.high} /> 元之间波动，
              {price}位于区间{d.position > 66.67 ? "上部" : d.position < 33.33 ? "下部" : "中部"}。
            </>
          )}
        </p>
        {d.position !== null && (
          <div
            className={styles.range}
            role="meter"
            aria-label={price + "在区间内的位置"}
            aria-valuemin={d.low}
            aria-valuemax={d.high}
            aria-valuenow={d.day.c}
          >
            <div>
              <span style={{ width: d.position + "%" }} />
            </div>
            <div>
              <NumberText n={d.low} />
              <NumberText n={d.high} />
            </div>
          </div>
        )}
        {expanded === 2 && (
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
  const [expanded, setExpanded] = useState<number | null>(null);
  const date = reading?.day.iso;
  return (
    <>
      <div className={styles.summary}>
        <header className={styles.reading}>
          <Ribbon />
          <div>
            <Sparkles size={16} />
            {reading?.closed ? "收盘解读" : reading ? "日线快照" : "日线解读"}
          </div>
          <h2>{reading?.headline ?? (busy ? "正在读取日线…" : "暂时没有可用的日线")}</h2>
          <p>
            {(data?.symbol === symbol && data?.name) || props.name}
            {date && <time dateTime={date}>{date.replaceAll("-", ".")}</time>}
          </p>
        </header>
        {failed && reading && (
          <p role="status" className={styles.warning}>
            更新未成功，以下沿用上次读取的日线。
          </p>
        )}
        {reading ? (
          <>
            <Notes data={reading} expanded={expanded} />
            {renderHistory?.(reading)}
            <span className={styles.origin}>
              {reading.source} · {reading.adjustment}
            </span>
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
      </div>
      <CopilotPrompts
        key={reading ? "reading" : "pending"}
        {...props}
        disabled={props.disabled || (busy && !reading)}
        onInspect={reading ? setExpanded : undefined}
        expanded={expanded}
      />
    </>
  );
}
