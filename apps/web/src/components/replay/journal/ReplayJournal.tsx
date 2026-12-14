"use client";

import { useEffect, useState } from "react";
import {
  Activity,
  ArrowRightLeft,
  ChartCandlestick,
  GitCompareArrows,
  ScanLine,
  Timer,
  Waypoints,
  X,
} from "lucide-react";
import { useAuthStore } from "@/stores/useAuthStore";
import type { ReplayJournalProps } from "../model";
import { CaptureDialog, MethodDialog } from "./JournalDialog";
import { dayInfo, pct, periodLabel, price, score, shortDay, type Prediction } from "./journal";
import { Spark } from "./Spark";
import { useReplayWriter } from "./useReplayBook";
import styles from "./journal.module.css";

type Info = NonNullable<ReturnType<typeof dayInfo>>;
type Result = NonNullable<ReturnType<typeof score>> & { day: string };

function DayStory({ props, info }: { props: ReplayJournalProps; info: Info }) {
  const { dates, index, period, mode, stocks, onSeek, onStock, onDuo, onPause } = props;
  const { bar, headline, text, history, count } = info;
  return (
    <>
      <dl className={styles.ohlc}>
        <div>
          <dt>开盘</dt>
          <dd>{price(bar?.open)}</dd>
        </div>
        <div>
          <dt>最高</dt>
          <dd>{price(bar?.high)}</dd>
        </div>
        <div>
          <dt>最低</dt>
          <dd>{price(bar?.low)}</dd>
        </div>
        <div>
          <dt>成交额</dt>
          <dd>{bar?.amount_yi != null ? price(bar.amount_yi) + " 亿" : "—"}</dd>
        </div>
      </dl>
      <section className={styles.story}>
        <span className={styles.label}>
          <Activity size={16} />
          {periodLabel(period)}强弱{count < stocks.length && " · " + count + " 只可比"}
        </span>
        <h3>{headline}</h3>
        <span className={styles.compact}>
          {periodLabel(period)} · {count} 只可比
        </span>
        <p>{text}</p>
        <div className={styles.history} role="group" aria-label="近七日名次">
          {history.map(({ day, at, rank }) => {
            const label = "回到 " + shortDay(day) + (rank == null ? " 暂无名次" : " 第 " + rank + " 位");
            return (
              <button
                key={day}
                title={label}
                aria-label={label}
                aria-current={at === index ? "date" : undefined}
                onClick={() => onSeek(at)}
              >
                {rank ?? "—"}
              </button>
            );
          })}
        </div>
      </section>
      <MethodDialog info={info} onPause={onPause} day={dates[index]} />
      <div className={styles.actions}>
        <button className={styles.subtle} onClick={onStock}>
          {mode === "stock" ? (
            <>
              <Waypoints size={15} />
              回到轨迹
            </>
          ) : (
            <>
              <ChartCandlestick size={15} />
              查看个股
            </>
          )}
        </button>
        <button className={styles.subtle} onClick={onDuo} disabled={stocks.length < 2}>
          {mode === "duo" ? (
            <>
              <ArrowRightLeft size={15} />
              互换主次
            </>
          ) : (
            <>
              <GitCompareArrows size={15} />
              加入对照
            </>
          )}
        </button>
        <CaptureDialog info={info} day={dates[index]} onPause={onPause} />
      </div>
    </>
  );
}

function Rail(props: ReplayJournalProps) {
  const { dates, index, period, practice, onExit, onStart, onReveal, onPause } = props;
  const { owner, save, saving } = useReplayWriter();
  const [result, setResult] = useState<Result | null>(null);
  const [failed, setFailed] = useState(false);
  const [invalid, setInvalid] = useState(false);
  const day = dates[index];
  useEffect(() => {
    if (practice || result?.day !== day) setResult(null);
    if (!practice) setInvalid(false);
  }, [day, practice, result?.day]);

  const info = dayInfo(props);
  if (!info) return <aside className={styles.rail}>请选择观察池中的股票。</aside>;
  const { stock, bar, dayRate, rank, count } = info;
  const outcome = !practice && result?.day === day ? result : null;
  const color = !dayRate ? "var(--replay-muted)" : dayRate > 0 ? "var(--up)" : "var(--down)";
  async function write(entry: Result) {
    setFailed(false);
    if (!(await save(entry.draft))) setFailed(true);
  }
  function answer(prediction: Prediction) {
    const outcome = score(props, prediction);
    if (!outcome) {
      setInvalid(true);
      return;
    }
    const item = { ...outcome, day: dates[index + 1] };
    setResult(item);
    void write(item);
    onReveal();
  }
  const close = () => (practice ? onExit() : setResult(null));
  return (
    <aside className={styles.rail} aria-label="当日解读">
      <div className={styles.top}>
        <span className={styles.label}>
          <ScanLine size={17} />
          当日解读
        </span>
        <time>{day}</time>
      </div>
      <div className={styles.identity}>
        <h2>{stock.name}</h2>
        <span>{stock.symbol.split(".")[0]}</span>
      </div>
      <div className={styles.quote}>
        <strong>{price(bar?.close)}</strong>
        <span style={{ color }} title="较上日收盘">
          {pct(dayRate)}
        </span>
      </div>
      <div className={styles.spark}>
        <Spark className={styles.line} stock={stock} index={index} large />
        <div>
          <time>{shortDay(dates[Math.max(0, index - 15)])}</time>
          <span>收盘价</span>
          <time>{shortDay(day)}</time>
        </div>
      </div>
      {practice || outcome ? (
        <>
          <section aria-live="polite" className={styles.exercise}>
            <div className={styles.top}>
              <span className={styles.label}>
                <Timer size={15} />
                {practice ? "回放练习 · 已隐藏后续行情" : "已揭晓"}
              </span>
              <button className={styles.icon} onClick={close} title="退出练习" aria-label="关闭练习面板">
                <X size={16} />
              </button>
            </div>
            {outcome ? (
              <>
                <h3>
                  {outcome.verdict}　{outcome.before} → {outcome.after}
                </h3>
                <p>
                  {outcome.detail}
                  {saving
                    ? "保存中…"
                    : failed
                      ? "未能写入档案。"
                      : owner
                        ? "已存入个人档案。"
                        : "已暂存本页。"}
                </p>
                <div className={styles.choices}>
                  {failed ? (
                    <button className={styles.subtle} onClick={() => void write(outcome)}>
                      重新保存
                    </button>
                  ) : (
                    <button className={styles.subtle} onClick={close}>
                      查看解读
                    </button>
                  )}
                  <button className={styles.primary} onClick={onStart} disabled={saving}>
                    继续练习
                  </button>
                </div>
              </>
            ) : (
              <>
                <h3>
                  {shortDay(day)} 排第 {rank ?? "—"}，次日呢？
                </h3>
                <p>
                  {invalid
                    ? "可比股票已变化，无法判定。请退出并换一天。"
                    : "比较 " +
                      count +
                      " 只股票的" +
                      periodLabel(period) +
                      "涨跌幅。" +
                      (owner ? "选择后存入个人档案。" : "结果仅本页暂存。")}
                </p>
                <div className={styles.choices}>
                  {(["上升", "不变", "下降"] as const).map((c) => (
                    <button
                      className={styles.subtle}
                      key={c}
                      onClick={() => answer(c)}
                      disabled={
                        invalid ||
                        saving ||
                        !rank ||
                        (rank === 1 && c === "上升") ||
                        (rank === count && c === "下降")
                      }
                    >
                      {c}
                    </button>
                  ))}
                </div>
              </>
            )}
          </section>
          <MethodDialog day={day} info={info} onPause={onPause} />
        </>
      ) : (
        <DayStory props={props} info={info} />
      )}
    </aside>
  );
}

export function ReplayJournal(props: ReplayJournalProps) {
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const key = [owner, props.selected, props.period, ...props.stocks.map((s) => s.symbol)].join("/");
  return <Rail key={key} {...props} />;
}
