"use client";

import Link from "next/link";
import { ArrowUpRight, CheckCheck, ClipboardList, History, RotateCw } from "lucide-react";
import { labels, measured, needsAttention, pages, sampleHref, when, type Case, type Check } from "./model";
import css from "./quality.module.css";

type Props = {
  check: Check;
  current?: Case;
  busy: boolean;
  historical: boolean;
  track: () => void;
  review: (row: Case) => void;
  load: (id: string) => void;
};

function Progress({ check }: { check: Check }) {
  const value = measured(check);
  if (!value) return null;
  const ratio = check.matched! / check.total!;
  return (
    <div className={css.measure} aria-label={"覆盖数量 " + value}>
      <div>
        <i style={{ width: ratio * 100 + "%" }} />
      </div>
      <b className="font-mono-num">{value}</b>
    </div>
  );
}

function Previous({ row, load }: { row: Case; load: (id: string) => void }) {
  return (
    <div className={css.previous}>
      <strong>{row.state === "open" ? "正在跟踪" : "已恢复"}</strong>
      <button onClick={() => load(row.first_run)} title="查看跟踪时的报告">
        <History size={13} /> <time>{when(row.opened_at)}</time> {row.initial.summary}
      </button>
      {row.reviewed_at && (
        <button onClick={() => load(row.last_run)} title="查看最近复查">
          <CheckCheck size={13} />
          <time>{when(row.reviewed_at)}</time> {row.latest.summary}
        </button>
      )}
    </div>
  );
}

function fact(value: string) {
  return /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/.test(value) ? when(value) : value;
}

export function Evidence({ check: c, current, busy, historical, track, review, load }: Props) {
  const active = current?.state === "open";
  return (
    <section className={css.evidence} data-state={c.state} aria-label="检查依据">
      <div className={css.top}>
        <h2>{c.label}</h2>
        <span className={css.state}>{labels[c.state]}</span>
        <time className="ml-auto text-xs text-ink2">{c.day}</time>
      </div>
      <div className={css.summary}>{c.summary}</div>
      <Progress check={c} />
      <dl className={css.facts}>
        <div>
          <dt>数据来源</dt>
          <dd>{c.source}</dd>
        </div>
        {Object.entries(c.facts).map(([k, v]) => (
          <div key={k}>
            <dt>{k}</dt>
            <dd className={/\d/.test(v) ? "font-mono-num" : ""}>{fact(v)}</dd>
          </div>
        ))}
        <div>
          <dt>影响页面</dt>
          <dd className={css.listLinks}>
            {c.impact
              .filter((href) => pages[href])
              .map((href) => (
                <Link href={href === "/admin/data" ? href + "/sync" : href} prefetch={false} key={href}>
                  {pages[href]}
                  <ArrowUpRight size={12} />
                </Link>
              ))}
          </dd>
        </div>
      </dl>

      {Boolean(c.examples?.length) && (
        <details className={css.examples} open>
          <summary>
            核对样本 <span className="font-mono-num">{c.examples?.length}</span>
          </summary>
          <ul>
            {c.examples?.map((item, index) => {
              const href = sampleHref(c, item.symbol);
              return (
                <li key={index}>
                  {href ? (
                    <Link className="font-mono-num" prefetch={false} href={href}>
                      {item.label}
                      <ArrowUpRight size={12} />
                    </Link>
                  ) : (
                    <span className={/^\d/.test(item.label) ? "font-mono-num" : ""}>{item.label}</span>
                  )}
                  <span>{item.note}</span>
                </li>
              );
            })}
          </ul>
        </details>
      )}
      <p className={css.step}>{c.next_step}</p>
      {current && <Previous row={current} load={load} />}
      <div className={css.actions}>
        {historical && (
          <button className="desk-button" onClick={() => load("")}>
            返回当前检查
          </button>
        )}
        {active && !historical && (
          <button className={css.primary} disabled={busy} onClick={() => review(current)}>
            <RotateCw size={14} />
            重新核查
          </button>
        )}
        {!active && needsAttention(c) && !historical && (
          <button className={css.primary} disabled={busy} onClick={track}>
            <ClipboardList size={14} />
            跟踪异常
          </button>
        )}
        {c.market === "US" ? (
          <Link className="desk-button" href="/admin/data/universe">
            核对标的池
          </Link>
        ) : (
          <Link className="desk-button" href="/admin/data/sync">
            查看同步记录
          </Link>
        )}
      </div>
    </section>
  );
}
