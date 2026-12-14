"use client";

import Link from "next/link";
import { ArrowUpRight, ChevronDown } from "lucide-react";
import type { ApiSignalReview, ApiSignalResult } from "@pgc-ai/api-contract";
import { fmtPct } from "@/lib/formatters";
import { checkTime } from "@/components/research/notebookModel";
import { goals, groups, ratios, resultLabel, type Group } from "./signalModel";
import { OutcomeBands } from "./OutcomeBands";
import css from "./SignalReview.module.css";

function moveClass(n?: number | null) {
  return n ? (n > 0 ? "text-up" : "text-down") : "text-ink1";
}

export function Measurement({
  data,
  choose,
  band,
}: {
  data: ApiSignalReview;
  choose: (group: Group) => void;
  band: (n: number | null) => void;
}) {
  const { hit, below, rated, coverage, universeHits } = ratios(data);
  const origin = data.signal_day;
  const pending = data.mode === "new";
  const market = data.comparable;
  return (
    <>
      <div className={css.period}>
        <time>{origin}</time>
        <span>{data.stage} · 信号日</span>
        {!pending && (
          <>
            <ArrowUpRight size={13} />
            <time>{data.day}</time>
            <span>核验日</span>
          </>
        )}
        <Link href={"/screener?day=" + origin}>
          查看当天筛选
          <ArrowUpRight size={13} />
        </Link>
      </div>
      {!pending && (
        <div className={css.totals}>
          <div className={css.numbers}>
            <dl>
              <div>
                <dt>入选达标率</dt>
                <dd>{hit}</dd>
              </div>
              <div>
                <dt>达标股覆盖率</dt>
                <dd>{coverage}</dd>
              </div>
              <div>
                <dt>入选平均涨跌</dt>
                <dd className={moveClass(data.mean_pct)}>
                  {data.mean_pct == null ? "—" : fmtPct(data.mean_pct)}
                </dd>
              </div>
              <div>
                <dt>同期可比平均</dt>
                <dd className={moveClass(data.market_mean_pct)}>
                  {data.market_mean_pct == null ? "—" : fmtPct(data.market_mean_pct)}
                </dd>
              </div>
            </dl>
            {data.missed != null && market != null ? (
              <p>
                起始 <b>{data.universe}</b> 只，连续可比 <b>{market}</b> 只。符合「{goals[data.target]}」的{" "}
                <b>{universeHits}</b> 只中，选中 <b>{data.hit}</b> 只，未选 <b>{data.missed}</b> 只。
              </p>
            ) : (
              <p>
                {data.state === "gap" ? "缺少连续留档。" : "未留存完整的同期对照范围。"}
                暂不计算覆盖率和漏选数。
              </p>
            )}
          </div>
          <OutcomeBands data={data} choose={band} />
        </div>
      )}
      <details className={css.method}>
        <summary>计算口径与留档时间{pending ? "" : " · " + rated + " 只可评"}</summary>
        <div>
          <p>
            信号留档 <time>{checkTime(data.published_at ?? null)}</time>
            {data.settled_at && (
              <>
                　核验留档 <time>{checkTime(data.settled_at)}</time>
              </>
            )}{" "}
            · 北京时间
          </p>
          <p>
            只取当日生效的策略及其原始跟踪名单，每条策略最多 12
            只。合并同一股票后等权统计。排序降权或暂停进入核心的原始信号仍可查。
          </p>
          {pending ? (
            <p>只列信号日已知的内容。到期后，切换到相应核验日查看结果。</p>
          ) : (
            <>
              <p>
                对照信号日已验证、有效成交且有前收价的股票。使用其后连续 {data.horizon}{" "}
                个交易日的收盘价与当日前收价比值连乘。缺价、缺档或停牌不计涨跌，按样本实际留存范围核验。
              </p>
              <p>
                命中按「{goals[data.target]}」判断。达标率与未达标率以可评入选股为分母，本组未达标率{" "}
                <b>{below}</b>。覆盖率是选中达标股占全部可比达标股的比例。未选达标只作对照。
              </p>
              <p>这是信号后的价格变化。未模拟成交，不含费用或滑点，与个人账户分开。</p>
            </>
          )}
        </div>
      </details>
      {!pending && (
        <div className={css.groups} role="group" aria-label="按核验结果筛选">
          {(Object.keys(groups) as Group[]).map((group) => {
            const value = data[group];
            return (
              <button
                key={group}
                onClick={() => choose(group)}
                aria-pressed={data.group === group && data.band == null}
                disabled={value == null}
              >
                {groups[group]}
                <b>{value ?? "—"}</b>
              </button>
            );
          })}
          {data.band != null && (
            <button className="!text-optic" onClick={() => band(null)}>
              清除涨跌筛选
            </button>
          )}
        </div>
      )}
    </>
  );
}

export function SignalLine({
  row,
  day,
  until,
  open,
  toggle,
}: {
  row: ApiSignalResult;
  day: string;
  until: string;
  open: boolean;
  toggle: () => void;
}) {
  const code = row.symbol.split(".")[0];
  return (
    <article data-open={open} className={css.card}>
      <button className={css.stock} onClick={toggle} aria-expanded={open}>
        <span className={css.label}>
          <strong>{row.name}</strong>
          {row.name !== code && <b>{code}</b>}
        </span>
        <span className={css.basis}>{row.sources.join(" · ") || "同周期对照"}</span>
        <span
          className={
            row.verdict === "missing" ? "text-gold" : row.verdict === "hit" ? "text-optic" : "text-ink2"
          }
        >
          {resultLabel[row.verdict]}
        </span>
        <b className={moveClass(row.change_pct)}>{row.change_pct == null ? "—" : fmtPct(row.change_pct)}</b>
        <ChevronDown className={css.chevron} size={14} />
      </button>
      {open && (
        <div className={css.details}>
          {row.missing_day && (
            <p className="text-gold">
              <time>{row.missing_day}</time> 起缺少连续收盘依据，未计入平均涨跌。
            </p>
          )}
          {row.reasons.length ? (
            row.reasons.map((x, i) => <p key={i}>{x}</p>)
          ) : (
            <p>
              {row.verdict === "missed"
                ? "当时未进入所选策略的跟踪名单。后续表现只用于核对筛选范围。"
                : "当时只留存了入选名单，缺少逐股说明。"}
            </p>
          )}
          <div className={css.links}>
            <Link href={"/research?" + new URLSearchParams({ symbol: row.symbol, day, cutoff: "1" })}>
              核对信号日
            </Link>
            {day !== until && (
              <Link href={"/replay?" + new URLSearchParams({ focus: row.symbol, day: until, cutoff: "1" })}>
                回放至核验日
              </Link>
            )}
          </div>
        </div>
      )}
    </article>
  );
}
