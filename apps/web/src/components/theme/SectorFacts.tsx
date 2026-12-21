import Link from "next/link";
import { ArrowUpRight, Check, CircleDashed, Minus, Zap } from "lucide-react";
import { fmtPct } from "@/lib/formatters";
import { replayHref } from "@/components/replay/model";
import { gateStatus, type Assessment, type Gate } from "./decisionFacts";
import { tone } from "./themeDiscovery";

function GateList({ title, items }: { title: string; items: Gate[] }) {
  const status = gateStatus(items);
  return (
    <section className="rounded-card bg-subtle/65 px-3 py-3">
      <div className="mb-3 flex items-center justify-between">
        <h3 className="font-semibold">{title}</h3>
        <span className={status === "符合条件" ? "text-optic" : "text-ink2"}>{status}</span>
      </div>
      <ul className="space-y-2 text-[11px] leading-4">
        {items.map((item) => (
          <li key={item.condition} className="flex items-start gap-2">
            {item.state === "pass" ? (
              <Check size={14} className="shrink-0 text-optic" />
            ) : item.state === "miss" ? (
              <Minus size={14} className="shrink-0 text-gold" />
            ) : (
              <CircleDashed size={14} className="shrink-0 text-ink2" />
            )}
            <div>
              <div>{item.condition}</div>
              <span className="font-mono-num text-ink2">
                {item.actual}
                {item.state === "unknown" && " · 有缺口"}
              </span>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}

export function SectorFacts({ data }: { data: Assessment }) {
  const { decision, summary } = data;
  return (
    <div className="space-y-4">
      <section className="space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          {data.prior_phase && <span className="text-ink2">{data.prior_phase} →</span>}
          <b className="text-sm text-optic">{data.phase}</b>
          <span className="ml-auto font-mono-num">
            第 {data.rank_today} 名 · {data.resonance_score.toFixed(1)} 分
          </span>
        </div>
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-xs leading-5">
          {(
            [
              ["短线", summary.short],
              ["趋势", summary.trend],
              ["资金", summary.flow],
            ] as const
          ).map(([key, value]) => (
            <div className="contents" key={key}>
              <dt className="text-ink2">{key}</dt>
              <dd className="font-mono-num">{value}</dd>
            </div>
          ))}
        </dl>
        {summary.conflict && (
          <p className="flex gap-1.5 text-gold">
            <Zap size={14} className="shrink-0" />
            {summary.conflict}
          </p>
        )}
        <p className="text-[11px] leading-5 text-ink2">
          {data.member_date ? "成分截至 " + data.member_date : "按当时可查的名录复算"}
          {" · "}有效 {data.member_count} / {data.member_total} 家 · 规则 {decision.version}
        </p>
      </section>
      <div className="grid gap-2 sm:grid-cols-2">
        <GateList title="早期线索" items={decision.early} />
        <GateList title="正式确认" items={decision.confirmed} />
      </div>
      <CoreChanges data={data} />
      {data.trend_leaders && <CoreChanges data={data} trend />}
    </div>
  );
}

function CoreChanges({ data, trend = false }: { data: Assessment; trend?: boolean }) {
  const leaders = trend ? (data.trend_leaders ?? []) : data.core_leaders;
  const changes = trend ? (data.trend_changes ?? []) : data.changes;
  const tickers = leaders.map((s) => s.symbol);
  return (
    <section className="space-y-2">
      <h3 className="flex flex-wrap items-center gap-2 font-semibold">
        {trend ? "趋势核心变化" : "短线核心变化"}
        {data.prior_day && <span className="font-mono-num font-normal text-ink2">对比 {data.prior_day}</span>}
      </h3>
      <p className="leading-5 text-ink2">
        {!data.prior_day
          ? "没有可核对的上一期。"
          : trend && !data.trend_comparable
            ? "缺少两期可比的五日涨幅。"
            : changes.length
              ? changes.map((c) => c.name + " " + c.change + "前五").join(" · ")
              : "连续有行情的成分股中，未发现前五名进出。"}
        {trend && <> 全板块 {data.trend_count ?? "—"} 只可核对，按 5 日正涨幅排序。</>}
      </p>
      <div className="flex flex-wrap gap-1.5">
        {leaders.map((s) => {
          const pct = "ret_5d_pct" in s ? s.ret_5d_pct : s.pct_chg;
          return (
            <Link
              key={s.symbol}
              href={replayHref(tickers, data.trade_date, s.symbol, 1) + "&cutoff=1"}
              className="inline-flex h-8 items-center gap-2 rounded-subtle bg-subtle px-2 hover:text-optic"
              title={"回放所选日期 · " + (trend ? "五日涨跌幅" : "当日涨跌幅")}
            >
              {s.name}
              <span className={"font-mono-num " + tone(pct)}>{fmtPct(pct)}</span>
              <ArrowUpRight size={12} />
            </Link>
          );
        })}
      </div>
    </section>
  );
}
