import { useState } from "react";
import { ArrowUpRight, CircleCheck, CircleHelp, CircleX } from "lucide-react";
import type { ApiAssessmentReport, ApiCheckResult, ApiDocket, ApiExercise } from "@pgc-ai/api-contract";
import { cost, elapsed, evidence, issues, misses, outcomes } from "./model";
import css from "./style.module.css";

const terms = { fact: "事实", counter: "反证", timing: "时点", gap: "缺口" };
const eastern = (s: string) => s.slice(0, 19).replace("T", " ");
const tag = ["甲", "乙"];
function Evidence({ data }: { data: ApiExercise }) {
  return (
    <details className={css.evidence}>
      <summary>公开摘录 · {data.material.length} 份</summary>
      <p>
        按美国证监会受理时间截取，营业收入和净利润为百万美元，摊薄每股收益为美元。受理时间不代表首次公开时间。
      </p>
      {data.material.map((r) => (
        <article key={r.id}>
          <a href={r.link} rel="noopener noreferrer" target="_blank">
            〔{r.id}〕{r.symbol} · {r.fiscal_year} 财年第 {r.quarter} 季度 <ArrowUpRight size={13} />
          </a>
          <div className="font-mono-num">
            期末 {r.period_end}　美东受理 {eastern(r.accepted)}
          </div>
          <div className="font-mono-num">
            营收 {r.revenue}　净利润 {r.income}　每股 {r.eps.toFixed(2)}
          </div>
        </article>
      ))}
    </details>
  );
}

function Decision({ result, side }: { result?: ApiCheckResult; side: string }) {
  const a = result?.response;
  const ok = result?.correct && result.traceable;
  return (
    <div data-good={ok}>
      <span>{side}</span>
      {!a ? <CircleHelp size={14} /> : ok ? <CircleCheck size={14} /> : <CircleX size={14} />}
      {a ? outcomes[a.verdict] : result ? "漏答" : "待评测"}
      {a && <small>{evidence(a.citations)}</small>}
      {a && !ok && (
        <small>
          {!result?.correct ? "判断有误" : ""}
          {!result?.traceable ? " 引证有误" : ""}
        </small>
      )}
    </div>
  );
}

export function ExerciseView({ packet, report }: { packet: ApiDocket; report?: ApiAssessmentReport }) {
  const [selectedIndex, setSelectedIndex] = useState(0);
  const [only, setOnly] = useState(false);
  const variants = packet.cases.map((c, j) => ({ c, j, miss: !!report && misses(report, j) }));
  const show = only ? variants.filter((x) => x.miss) : variants;
  const current = show.find((x) => x.j === selectedIndex) ?? show[0];
  const records = report?.results.filter((r) => r.case === current?.j).sort((a, b) => a.method - b.method);
  return (
    <section className={css.exercise}>
      <div className={css.row}>
        <b>
          {packet.title} · {packet.cases.length} 例
        </b>
        {report && (
          <button className="desk-button" aria-pressed={only} onClick={() => setOnly(!only)}>
            仅看有误和未完成 · {variants.filter((s) => s.miss).length}
          </button>
        )}
      </div>
      <div className={css.choices} role="group" aria-label="选择案例">
        {show.map(({ j, c, miss }) => (
          <button key={j} aria-pressed={j === current?.j} onClick={() => setSelectedIndex(j)}>
            <span>{j + 1}</span>
            {c.title}
            {miss && <i title="存在错误、缺口或未完成" />}
          </button>
        ))}
      </div>
      {!current ? (
        <p>当前已评结果中没有需要复核的案例。</p>
      ) : (
        <>
          <div className="font-mono-num text-ink2">美东截止 {eastern(current.c.cutoff)}</div>
          <Evidence data={current.c} />
          {!!records?.length && (
            <div className={css.receipts}>
              {records.map((r) => (
                <div key={r.method} data-error={!!r.issue}>
                  <b>{tag[r.method]}</b> {r.issue ? issues[r.issue] : elapsed(r.elapsed_ms)}
                  {r.issue && r.elapsed_ms != null && " · " + elapsed(r.elapsed_ms)}
                  {report?.methods[r.method].mode === "platform" && " · " + cost(r.cost)}
                </div>
              ))}
            </div>
          )}
          {current.c.checks.map((q, n) => (
            <article key={current.j + "-" + n} className={css.probe}>
              <div className={css.question}>
                <span>{terms[q.kind]}</span>
                <b>{q.text}</b>
              </div>
              {report && (
                <div className={css.judgments}>
                  {tag.map((t, j) => (
                    <Decision key={t} side={t} result={records?.find((r) => r.method === j)?.details[n]} />
                  ))}
                </div>
              )}
              <div className={css.key}>
                <strong>
                  核对依据 · {outcomes[q.expected]} {evidence(q.evidence)}
                </strong>
                <p>{q.note}</p>
              </div>
            </article>
          ))}
        </>
      )}
    </section>
  );
}
