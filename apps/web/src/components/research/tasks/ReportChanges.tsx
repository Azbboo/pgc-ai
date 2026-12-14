import { ArrowRight } from "lucide-react";
import { fmtPrice, fmtPct } from "@/lib/formatters";
import type { Report } from "./model";
import t from "./Tasks.module.css";

type Quote = Report["evidence"]["quotes"][number];

function price(row?: Quote) {
  return !row || !Number.isFinite(row.close)
    ? "缺价"
    : fmtPrice(row.close) + " 元" + (Number.isFinite(row.pct) ? "（" + fmtPct(row.pct) + "）" : "");
}

function closingChanges(older: Report, newer: Report) {
  const before = new Map(older.evidence.quotes.map((v) => [v.symbol, v]));
  const after = new Map(newer.evidence.quotes.map((v) => [v.symbol, v]));
  const lines: string[] = [];
  for (const symbol of new Set([...older.scope.symbols, ...newer.scope.symbols])) {
    const a = before.get(symbol);
    const b = after.get(symbol);
    const name = b?.name || a?.name || symbol.slice(0, 6);
    if (!older.scope.symbols.includes(symbol)) lines.push("加入 " + name);
    else if (!newer.scope.symbols.includes(symbol)) lines.push("移除 " + name);
    else if (price(a) !== price(b)) lines.push(name + "　" + price(a) + " → " + price(b));
  }
  return lines;
}

// Compare the stored texts and observations, never infer a change of stance from new wording.
export function reportChanges(a: Report, b: Report) {
  const [older, newer] = a.revision < b.revision ? [a, b] : [b, a];
  const old = older.evidence,
    recent = newer.evidence;
  const lines = closingChanges(older, newer);
  const tags = [];
  if (older.scope.question !== newer.scope.question) tags.push("问题调整");
  if (
    older.depth !== newer.depth ||
    older.provider !== newer.provider ||
    older.scope.style !== newer.scope.style ||
    older.scope.framework !== newer.scope.framework ||
    older.scope.challenge !== newer.scope.challenge
  )
    tags.push("研究方式有调整");
  if (old.day !== recent.day) tags.push("日线 " + (old.day ?? "缺失") + " → " + (recent.day ?? "缺失"));
  if (lines.length) tags.push("对象或收盘有变化");
  if (old.issues.includes("events") || recent.issues.includes("events")) tags.push("公开资料未能完整核对");
  else {
    const prior = new Set(old.events.map((e) => e.id));
    const next = new Set(recent.events.map((e) => e.id));
    const added = recent.events.filter((e) => !prior.has(e.id));
    const removed = old.events.filter((e) => !next.has(e.id));
    if (added.length) tags.push("多收录 " + added.length + " 条");
    if (removed.length) tags.push(removed.length + " 条未再收录");
    if (old.event_count !== old.events.length || recent.event_count !== recent.events.length)
      tags.push("仅比较留存的公开资料");
    for (const event of added)
      lines.push("第 " + newer.revision + " 版收录　" + event.symbol.slice(0, 6) + "　" + event.title);
    for (const event of removed)
      lines.push("第 " + older.revision + " 版收录　" + event.symbol.slice(0, 6) + "　" + event.title);
  }
  const summary = (r: Report) => r.model?.conclusion ?? r.analysis.summary;
  const directions = (r: Report) =>
    r.analysis.comparisons?.map((c) => c.symbol + c.topic + String(c.opposed)).sort();
  if (
    older.analysis.comparisons &&
    newer.analysis.comparisons &&
    JSON.stringify(directions(older)) !== JSON.stringify(directions(newer))
  )
    tags.push("交叉核对结果有变化");
  const counters = (r: Report) => [...r.analysis.counter, ...(r.model?.counter ?? [])];
  const gaps = (r: Report) => [...r.analysis.gaps, ...(r.model?.missing ?? [])];
  if (summary(older) !== summary(newer)) tags.push("结论文字有更新");
  if (JSON.stringify(counters(older)) !== JSON.stringify(counters(newer))) tags.push("反证有更新");
  if (JSON.stringify(gaps(older)) !== JSON.stringify(gaps(newer))) tags.push("缺口有更新");
  return { older, newer, tags, lines };
}

export function ReportChanges({ a, b }: { a: Report; b: Report }) {
  const { older, newer, tags, lines } = reportChanges(a, b);
  const headline = (
    <span className="inline-flex w-fit flex-wrap items-center gap-x-1.5 align-middle">
      <span className="inline-flex items-center gap-1 font-mono-num text-optic">
        第 {older.revision} 版 <ArrowRight size={12} /> 第 {newer.revision} 版
      </span>
      {tags.length ? tags.join(" · ") : "收盘、收录条目、结论与反证未见变化"}
    </span>
  );
  return lines.length ? (
    <details className={t.details}>
      <summary>{headline}　查看差异</summary>
      <ul className="grid gap-1.5">
        {lines.map((line, i) => (
          <li key={i} className="font-mono-num">
            {line}
          </li>
        ))}
      </ul>
    </details>
  ) : (
    <p className="text-ink2">{headline}</p>
  );
}
