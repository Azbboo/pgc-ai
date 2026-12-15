"use client";

import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { Fragment, useState } from "react";
import Link from "next/link";
import { BookmarkPlus, GitCompareArrows } from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import { fmtPrice, fmtPct } from "@/lib/formatters";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { checkTime } from "../notebookModel";
import { reportStockHref } from "@/lib/decisionSource";
import { CitedLine, Materials, type Sources } from "./Citations";
import { EventSource } from "../ThesisVersions";
import { library, useWrite } from "../library/client";
import { depths, engines, jobs, styles, type Job, type Report } from "./model";
import { CrossChecks } from "./CrossChecks";
import { ReportChanges } from "./ReportChanges";
import { ReportPlanner } from "./ReportPlanner";
import { notice } from "./Review";
import s from "../library/Library.module.css";
import t from "./Tasks.module.css";

type Follow = (report: Report, frozen: boolean) => void;

function List({ items, title, refs }: { items: string[]; title?: string; refs?: Sources }) {
  return !items.length ? null : (
    <section>
      {title && <h4>{title}</h4>}
      <ol>
        {items.map((line, i) => (
          <li key={i}>{refs ? <CitedLine text={line} sources={refs} /> : line}</li>
        ))}
      </ol>
    </section>
  );
}

function Paper({ r, follow }: { r: Report; follow: Follow }) {
  const { analysis: a, evidence: d, model: m, scope: q } = r;
  const canFreeze = !d.memories.length && !d.materials.length && !d.method;
  const store = useWrite(
    (doc: Report) =>
      library.save({
        kind: "report",
        title:
          "研究 · " +
          doc.scope.question.replace(/[\s]+/g, " ").slice(0, 100) +
          " · 第 " +
          doc.revision +
          " 版",
        source_id: doc.key,
        source_revision: doc.revision,
        source: "",
        body: "",
      }),
    () => {
      useTerminalStore.getState().pushToast({ tone: "success", title: "本版报告已存入个人资料库" });
    }
  );
  return (
    <article
      className={t.reading}
      data-research-symbols={q.symbols.join(",")}
      data-research-day={d.day ?? undefined}
    >
      <header>
        <p className="text-ink2">
          第 {r.revision} 版 · {engines[r.provider]} · {depths[r.depth]} · {styles[q.style]} · {r.cost} 点
        </p>
        <h3 className="my-2 whitespace-pre-wrap">{q.question}</h3>
        <p className="flex flex-wrap gap-x-3 text-xs text-ink2">
          <span>
            日线至 <time className="font-mono-num text-ink1">{d.day ?? "无有效日期"}</time>
          </span>
          <span>
            资料检索至 <time className="font-mono-num">{checkTime(d.until)}</time>
          </span>
          <span>
            交付 <time className="font-mono-num">{checkTime(r.recorded_at)}</time>
          </span>
        </p>
      </header>
      <blockquote>
        <b className="text-xs text-optic">{m ? "模型解读 · 待核对" : "规则核验 · 条件判断"}</b>
        <div className="mt-1 text-sm leading-6">
          {m ? <CitedLine text={m.conclusion} sources={m.sources} /> : a.summary}
        </div>
      </blockquote>
      {!!m && (
        <>
          <List title="解读依据" refs={m.sources} items={m.reasons} />
          <List title="反方判断" refs={m.sources} items={m.counter} />
          <List title="模型指出的缺口" refs={m.sources} items={m.missing} />
          <details className={t.details}>
            <summary>查看引用材料 · {m.sources.length} 条</summary>
            <Materials sources={m.sources} />
          </details>
        </>
      )}
      {!!d.quotes.length ? (
        <section>
          <h4>
            行情事实　<span className="font-mono-num">{d.day}</span> · 有效收盘 {a.coverage}/
            {q.symbols.length}
          </h4>
          <div className={t.quotes + " font-mono-num"}>
            <span>股票</span>
            <span>收盘</span>
            <span>当日</span>
            <span>近5日</span>
            <span>近20日</span>
            {d.quotes.map((x) => (
              <Fragment key={x.symbol}>
                <Link
                  href={reportStockHref(x.symbol, d.day, r)}
                  className="text-optic"
                  title={"研究 " + x.symbol.slice(0, 6) + (d.day ? " · 截至 " + d.day : "")}
                >
                  {x.name}
                  <small className="block leading-none text-ink2">{x.symbol.slice(0, 6)}</small>
                </Link>
                <span>{fmtPrice(x.close)}</span>
                {[x.pct, x.change5, x.change20].map((v, i) => (
                  <span key={i} className={(v ?? 0) > 0 ? "text-up" : (v ?? 0) < 0 ? "text-down" : ""}>
                    {fmtPct(v)}
                  </span>
                ))}
              </Fragment>
            ))}
          </div>
          <p className="mt-2 text-xs text-ink2">
            {d.start} 至 {d.day} · 未复权收盘。多日涨跌按连续有效日涨跌复合，缺价或不足期留空。
          </p>
        </section>
      ) : (
        <p>暂未取得对应行情，无法验证价格表现。</p>
      )}
      {!!a.comparisons?.length && <CrossChecks day={d.day} pairs={a.comparisons} />}
      <List title="规则反证与限制" items={a.counter} />
      <List title="待补资料" items={a.gaps} />
      {d.method && (
        <p>
          个人方法「{d.method.title}」第 {d.method.revision} 版 ·{" "}
          {d.issues.includes("method")
            ? "核验失败"
            : !d.day
              ? "缺少当日行情"
              : d.hits.length
                ? "当日入选 " + d.hits.map((v) => v.slice(0, 6)).join("、")
                : "当日未入选"}
        </p>
      )}
      <div className="grid gap-2">
        <p className="text-ink2">核查框架　{a.frame}</p>
        {a.roles.map((x) => (
          <details className={t.details} key={x.role} open={q.output === "detailed"}>
            <summary>
              {x.title}　
              <span className="text-xs text-ink2">
                {x.facts.length} 项事实 · {x.checks.length} 项判断{x.gaps.length ? " · 待补资料" : ""}
              </span>
            </summary>
            <List items={x.facts} />
            <List title="条件判断" items={x.checks} />
            <List title="限制" items={x.gaps} />
          </details>
        ))}
        <details className={t.details}>
          <summary>
            公开资料 · 匹配 {d.event_count} 条，留存 {d.events.length} 条
          </summary>
          <p className="text-xs text-ink2">
            {checkTime(d.from_news)} 至 {checkTime(d.until)} · 按首次收录时间核对。
          </p>
          <div className="mt-2 grid gap-2">
            {d.events.map((item) => (
              <EventSource key={item.id} item={item} />
            ))}
          </div>
        </details>
        {(q.excerpt || d.memories.length > 0 || d.materials.length > 0) && (
          <details className={t.details}>
            <summary>本人随附的背景与资料</summary>
            {q.excerpt && (
              <p className="whitespace-pre-wrap">
                {q.source}　{q.excerpt}
              </p>
            )}
            {d.memories.map((mem) => (
              <p key={mem.key}>
                {checkTime(mem.confirmed_at)} 确认　{mem.content}
              </p>
            ))}
            {d.materials.map((doc) => (
              <section key={doc.key}>
                <h4>
                  {doc.title} · 第 {doc.revision} 版
                </h4>
                <p className="text-ink2">
                  {doc.source}
                  {doc.truncated && " · 节选"}
                </p>
                <p className="whitespace-pre-wrap">{doc.excerpt}</p>
              </section>
            ))}
          </details>
        )}
      </div>
      <List title="继续核实" items={a.questions} />
      <ReportPlanner report={r} key={r.key + r.revision} />
      <div className={s.head}>
        <button className={s.primary} onClick={() => follow(r, false)}>
          按最新资料追问
        </button>
        {canFreeze && (
          <button className="desk-button" onClick={() => follow(r, true)}>
            沿用当时证据
          </button>
        )}
        {store.isSuccess ? (
          <Link href="/agent?mode=library" className="desk-button !text-optic">
            查看资料库
          </Link>
        ) : (
          <button className="desk-button" disabled={store.isPending} onClick={() => store.mutate(r)}>
            <BookmarkPlus size={14} />
            存入资料库
          </button>
        )}
      </div>
      {!canFreeze && <p className="text-xs text-ink2">原版引用了个人资料，追问时需重新选择和授权。</p>}
      {store.isError && <p role="alert">{notice(store.error)}</p>}
    </article>
  );
}

function useReport(owner: string, key: string, revision: number | undefined) {
  return useQuery({
    queryKey: ["user", owner, "jobs", "report", key, revision],
    enabled: !!revision,
    queryFn: ({ signal }) => jobs.report({ key, revision: revision! }, signal),
    staleTime: Infinity,
    retry: false,
  });
}

function Load({ query, follow }: { query: ReturnType<typeof useReport>; follow: Follow }) {
  const r = query.data;
  if (!r)
    return query.isError ? (
      <button className="desk-button" onClick={() => void query.refetch()}>
        报告暂不可读，重试
      </button>
    ) : (
      <p>正在读取本版报告…</p>
    );
  return <Paper key={r.key + r.revision} r={r} follow={follow} />;
}

function Versions({
  total,
  value,
  choose,
  label,
  exclude,
}: {
  total: number;
  value: number;
  choose: (val: number) => void;
  label: string;
  exclude?: number;
}) {
  return (
    <div className="max-w-44">
      <PrecisionSelect
        variant="compact"
        aria-label={label}
        value={value}
        onChange={(nextValue) => choose(Number(nextValue))}
        options={Array.from({ length: total }, (_, i) => ({
          value: total - i, disabled: total - i === exclude, label: `${label} · 第 ${total - i} 版`,
        }))}
      />
    </div>
  );
}

export function Reading({
  owner,
  job,
  revision,
  switchTo,
  follow,
}: {
  owner: string;
  job: Job;
  revision: number;
  switchTo: (v: number) => void;
  follow: Follow;
}) {
  const [comparison, setComparison] = useState<number>();
  const [detail, setDetail] = useState<number>();
  const neighbor = revision > 1 ? revision - 1 : 2;
  const compare = comparison === revision ? neighbor : comparison;
  const primary = useReport(owner, job.key, revision);
  const secondary = useReport(owner, job.key, compare);
  const view = (v: number) => {
    if (compare === v) setComparison(revision);
    setDetail(undefined);
    switchTo(v);
  };
  return (
    <div className="grid min-w-0 gap-3">
      <div className={s.head}>
        <Versions label="报告" value={revision} choose={view} total={job.finished} />
        {job.finished > 1 && (
          <button
            className="desk-button"
            aria-pressed={!!compare}
            onClick={() => {
              setDetail(undefined);
              setComparison(compare ? undefined : neighbor);
            }}
          >
            <GitCompareArrows size={14} />
            {compare ? "结束对照" : "版本对照"}
          </button>
        )}
        {compare && (
          <Versions
            label="对照"
            value={compare}
            choose={setComparison}
            total={job.finished}
            exclude={revision}
          />
        )}
        {revision !== job.finished && (
          <button className="desk-button ml-auto" onClick={() => view(job.finished)}>
            回到最新
          </button>
        )}
      </div>
      {compare && primary.data && secondary.data && <ReportChanges a={primary.data} b={secondary.data} />}
      {compare && (
        <div role="group" aria-label="阅读版本" className={t.reader}>
          <button aria-pressed={detail !== compare} onClick={() => setDetail(undefined)}>
            读第 {revision} 版
          </button>
          <button aria-pressed={detail === compare} onClick={() => setDetail(compare)}>
            读第 {compare} 版
          </button>
        </div>
      )}
      <div className={compare ? t.pair : "grid min-w-0"} data-side={detail === compare ? 2 : 1}>
        <Load query={primary} follow={follow} />
        {compare && <Load query={secondary} follow={follow} />}
      </div>
    </div>
  );
}
