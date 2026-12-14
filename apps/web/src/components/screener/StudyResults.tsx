"use client";

import Link from "next/link";
import { useState } from "react";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import { replayStock, researchHref } from "@/components/theme/discoveryRoute";
import { metrics, type Field, type StudyResult } from "./studyModel";
import { StudyHits } from "./StudyHits";

function Delta({ value }: { value: number | null }) {
  return (
    <span className={"font-mono-num tabular-nums " + (!value ? "text-ink1" : value > 0 ? "text-up" : "text-down")}>
      {value == null ? "—" : fmtPct(value)}
    </span>
  );
}

export function StudyResults({
  result,
  prior,
  saved,
}: {
  result: StudyResult;
  prior?: StudyResult;
  saved?: boolean;
}) {
  const [idx, setIdx] = useState(0);
  const { summary: s, study, days } = result;
  const current = days[idx] ?? days[0];
  if (!current) return <p>所选日期暂无有效收盘行情。</p>;
  return (
    <div className="space-y-4">
      <section className="rounded-[var(--desk-round)] bg-subtle p-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-1">
          <strong className="text-ink1">
            {saved ? "已保存的回测" : "历史回测"} · {s.days} 日
          </strong>
          <span className="font-mono-num tabular-nums text-[11px]">
            {study.start} — {study.end}
          </span>
        </div>
        <dl className="grid grid-cols-2 gap-y-3 md:grid-cols-4">
          <div>
            <dt>已完成</dt>
            <dd className="font-mono-num tabular-nums mt-1 text-lg text-ink1">{s.samples} 笔</dd>
          </div>
          <div>
            <dt>平均涨跌</dt>
            <dd className="mt-1 text-lg">
              <Delta value={s.average} />
            </dd>
          </div>
          <div>
            <dt>正收益占比</dt>
            <dd className="font-mono-num tabular-nums mt-1 text-lg text-ink1">
              {s.positive == null ? "—" : fmtPct(s.positive, 1, false)}
            </dd>
          </div>
          <div>
            <dt>最弱一笔</dt>
            <dd className="mt-1 text-lg">
              <Delta value={s.worst} />
            </dd>
          </div>
        </dl>
        <p className="mt-3 leading-5">
          待观察 {s.waiting} 笔 · 观察中断 {s.missing} 笔 · 每笔扣除 {fmtPct(study.cost_bps / 100, 2, false)}
        </p>
        {!!result.missing_days?.length && (
          <details className="mt-2 text-gold">
            <summary className="cursor-pointer">
              缺少 {result.missing_days.length} 个交易日的全市场行情，相关观察已中断
            </summary>
            <p className="font-mono-num tabular-nums mt-1 leading-5">{result.missing_days.join(" · ")}</p>
          </details>
        )}
        {prior && (
          <p role="status" className="mt-1.5 text-optic">
            {prior.digest === result.digest
              ? "与保存时的条件和结果一致。"
              : "与旧版有变化，原记录已保留。原均值 " +
                (prior.summary.average == null ? "待核" : fmtPct(prior.summary.average)) +
                "，共 " +
                prior.summary.samples +
                " 笔。"}
          </p>
        )}
      </section>
      <section>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="font-medium text-ink1">每日命中</h3>
          <div className="flex items-center">
            <button
              className="desk-button"
              aria-label="上个信号日"
              disabled={idx >= days.length - 1}
              onClick={() => setIdx(idx + 1)}
            >
              <ChevronLeft size={14} />
            </button>
            <select
              aria-label="核对信号日"
              className="font-mono-num tabular-nums rounded-lg bg-subtle px-2 py-1.5"
              value={idx}
              onChange={(e) => setIdx(Number(e.target.value))}
            >
              {days.map((d, i) => (
                <option key={d.day} value={i}>
                  {d.day}
                </option>
              ))}
            </select>
            <button
              className="desk-button"
              aria-label="下个信号日"
              disabled={!idx}
              onClick={() => setIdx(idx - 1)}
            >
              <ChevronRight size={14} />
            </button>
          </div>
        </div>
        <StudyHits days={days} missing={result.missing_days} current={idx} select={setIdx} />
        <div aria-live="polite" className="my-2 flex flex-wrap gap-x-3 gap-y-1 text-[11px]">
          <span>扫描 {current.scanned} 只</span>
          <span>可判断 {current.covered} 只</span>
          <span className="text-optic">命中 {current.matched} 只</span>
          <span>入选 {current.picks.length} 只</span>
          {current.outcome.samples > 0 && (
            <span>
              已完成 {current.outcome.samples} 笔 · 均值 <Delta value={current.outcome.average} />
            </span>
          )}
        </div>
        {current.covered < current.scanned && (
          <p className="text-[11px] leading-5 text-gold">
            {current.scanned - current.covered} 只缺少必要指标，暂时无法判断。
          </p>
        )}
        {current.matched > current.sortable && (
          <p className="text-[11px] leading-5 text-gold">
            {current.matched - current.sortable} 只命中后缺少排序依据。
          </p>
        )}
      </section>
      <ol className="space-y-1.5">
        {current.picks.map((p) => (
          <li
            key={p.symbol}
            className="flex flex-wrap items-center justify-between gap-2 rounded-[var(--subtle-radius)] bg-subtle px-3 py-2.5"
          >
            <div className="min-w-0 flex-1 basis-48">
              <div className="flex flex-wrap items-center gap-2">
                <Link
                  className="font-semibold text-ink1 hover:text-optic"
                  href={replayStock(p.symbol, current.day)}
                >
                  {p.name}
                </Link>
                <span className="font-mono-num tabular-nums text-[11px]">{p.symbol.split(".")[0]}</span>
                <span className="font-mono-num tabular-nums text-ink1">{fmtPrice(p.price)}</span>
              </div>
              <div className="mt-1 flex flex-wrap gap-x-2 text-[11px] leading-5">
                {Object.entries(p.values).map(([key, v]) => (
                  <span key={key}>
                    {metrics[key as Field][0]}{" "}
                    <b className="font-mono-num tabular-nums font-normal">
                      {v == null ? "—" : v + metrics[key as Field][1]}
                    </b>
                  </span>
                ))}
              </div>
            </div>
            <div className="flex w-full flex-wrap items-center justify-end gap-2 sm:w-auto">
              <span className="mr-auto text-[11px]">
                {p.status === "missing" ? (
                  "行情不连续"
                ) : p.status === "waiting" ? (
                  "待观察"
                ) : (
                  <>
                    {p.until?.slice(-5)} <Delta value={p.change} />
                  </>
                )}
              </span>
              <Link href={replayStock(p.symbol, current.day)} className="desk-button">
                回放
              </Link>
              <Link
                className="desk-button"
                href={researchHref("screener", p.symbol, current.day, "当日选股实验命中") + "&cutoff=1"}
              >
                当日研究
              </Link>
            </div>
          </li>
        ))}
      </ol>
      {!current.picks.length && (
        <p className="rounded-[var(--subtle-radius)] bg-subtle p-4 leading-6 text-ink1">
          {!current.covered
            ? "该日缺少可判断条件的数据。"
            : current.matched
              ? "缺少可用于排序的指标。"
              : "该日可判断的标的均未满足条件。"}
          可以换一天核对。
        </p>
      )}
      <p className="text-[11px] leading-5">
        观察信号日收盘后 {study.horizon}{" "}
        个交易日，按参考昨收逐日连乘，逐笔等权。跨日样本可能重叠，未核验涨跌停可成交性。结果仅用于研究，不能视为实盘收益。
      </p>
    </div>
  );
}
