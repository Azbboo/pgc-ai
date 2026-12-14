"use client";

import { ArrowRight, ChevronDown } from "lucide-react";
import { reviewMetric } from "@/lib/reviewMetric";
import type { EmotionHeaderData, EmotionPulseMetrics } from "@/types/terminal";
import { ReviewSimpleEmotionChart } from "./ReviewSimpleEmotionChart";
import css from "./ReviewPulse.module.css";

function tone(value: number | null) {
  return !value || !Number.isFinite(value) ? "" : value > 0 ? "text-up" : "text-down";
}

function Breadth({ pulse: p }: { pulse: EmotionPulseMetrics }) {
  const parts = [
    { label: "上涨", count: p.up_count, color: "var(--up)" },
    { label: "平盘", count: p.flat_count, color: "var(--ink-2)" },
    { label: "下跌", count: p.down_count, color: "var(--down)" },
  ];
  const known = parts.every((row) => row.count != null && Number.isFinite(row.count) && row.count >= 0);
  return (
    <div className={css.breadth}>
      <div className={css.rises}>
        {parts.map(({ label, count }, idx) => (
          <span key={label}>
            {label}{" "}
            <b className={"font-mono-num " + ["text-up", "text-ink2", "text-down"][idx]}>
              {reviewMetric(count)}
            </b>
          </span>
        ))}
      </div>
      {known && parts.some((part) => part.count) && (
        <div className={css.balance} aria-hidden="true">
          {parts.map(
            (part) =>
              !!part.count && <i key={part.label} style={{ flex: part.count, background: part.color }} />
          )}
        </div>
      )}
    </div>
  );
}

export function ReviewPulse({
  header: h,
  day,
  select,
}: {
  header: EmotionHeaderData;
  day: string;
  select: (iso: string) => void;
}) {
  const p = h.pulse_metrics;
  const value =
    p.turnover_yi != null && p.turnover_yi >= 10000
      ? reviewMetric(p.turnover_yi, 2, " 万亿", false, 10000)
      : reviewMetric(p.turnover_yi, 0, " 亿");
  const mood = h.temperature == null ? "情绪待补" : h.stage_label + "期";
  return (
    <section className={css.pulse} aria-label="当日市场情绪">
      <div data-mood={h.stage_key} className={"panel-card " + css.digest}>
        <header className={css.heading}>
          <h2>{mood}</h2>
          {h.temperature != null && (
            <strong className="font-mono-num" title="市场情绪温度">
              {reviewMetric(h.temperature, 0, "°")}
            </strong>
          )}
          {p.feel_tag && <span>{p.feel_tag}</span>}
          {h.inflection_tag && <em>{h.inflection_tag}</em>}
        </header>
        <Breadth pulse={p} />
        <dl className={css.stats}>
          <div>
            <dt>两市成交额</dt>
            <dd className="font-mono-num">{value}</dd>
            <small>
              较昨日{" "}
              <b className={"font-mono-num " + tone(p.turnover_diff_yi)}>
                {reviewMetric(p.turnover_diff_yi, 0, "亿", true)}
              </b>
            </small>
          </div>
          <div>
            <dt>涨停 / 跌停</dt>
            <dd className="font-mono-num">
              <b className="text-up">{reviewMetric(p.zt_count)}</b> /{" "}
              <b className="text-down">{reviewMetric(p.dt_count)}</b>
            </dd>
            <small>
              炸板 <b className="font-mono-num">{reviewMetric(p.break_count, 0, " 家")}</b>
            </small>
          </div>
          <div>
            <dt>最高连板</dt>
            <dd className="font-mono-num">{reviewMetric(p.max_board, 0, " 板")}</dd>
            <small>
              昨涨停反馈{" "}
              <b className={"font-mono-num " + tone(p.yes_zt_avg_pct)}>
                {reviewMetric(p.yes_zt_avg_pct, 2, "%", true)}
              </b>
            </small>
          </div>
        </dl>
        {!!h.tomorrow_expectation && (
          <p className={css.clue} title={h.tomorrow_expectation}>
            <ArrowRight size={14} />
            <strong>次日观察</strong><span className="truncate">{h.tomorrow_expectation}</span>
          </p>
        )}
        <details className={css.detail}>
          <summary>
            <span>
              上涨占比 <b className="font-mono-num">{reviewMetric(p.red_ratio_pct, 0, "%")}</b>
            </span>
            <span>
              情景仓位参考{" "}
              <b className="font-mono-num">
                {h.position_cap_pct == null ? "样本不足" : "≤ " + reviewMetric(h.position_cap_pct, 0, "%")}
              </b>
            </span>
            <span>
              统计说明 <ChevronDown size={12} />
            </span>
          </summary>
          <p>{h.one_liner}</p>
          {h.tomorrow_expectation && <p>次日观察　{h.tomorrow_expectation}</p>}
          <p>{p.coverage_note}</p>
          <p>
            炸板率 {reviewMetric(p.break_rate_pct, 0, "%")}　昨日涨停样本{" "}
            {reviewMetric(p.yes_sample_count, 0, " 家")}。仓位为历史情景参考，未考虑个人持仓。
          </p>
        </details>
      </div>
      <ReviewSimpleEmotionChart cycle15d={h.cycle_15d ?? []} selectedIso={day} onSelectDate={select} />
    </section>
  );
}
