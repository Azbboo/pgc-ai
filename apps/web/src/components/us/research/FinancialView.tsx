"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { ArrowUpRight, CalendarClock, ChevronDown, RefreshCw } from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import type { ApiReport, ApiResults, ApiUsUniverseSymbolItem } from "@pgc-ai/api-contract";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { request } from "@/lib/httpClient";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import { easternStamp } from "../usSession";
import { beijing, beijingInstant, filingPage, filingRequest, issuerUrl, stocks, tone } from "./links";
import { WindowFacts } from "./WindowFacts";
import css from "./StockResearch.module.css";

const marketTime = { before: "盘前", during: "盘中", after: "盘后", closed: "休市日" };
const millions = (n?: number | null) =>
  n == null ? "—" : (n / 1e6).toLocaleString("zh-CN", { maximumFractionDigits: 2 });
const fiscal = (row: ApiReport) => row.release.fiscal_year + " 财年 · 第 " + row.release.quarter + " 季度";

function Exhibit({ row, history }: { row: ApiReport; history: boolean }) {
  const filing = row.release;
  return (
    <section className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <strong className="mr-auto text-base">{fiscal(row)}</strong>
        <a href={row.index_url} target="_blank" rel="noreferrer" className={css.quiet}>
          受理记录 <ArrowUpRight size={13} />
        </a>
        <a href={row.source_url} target="_blank" rel="noreferrer" className={css.tap}>
          财报原文 <ArrowUpRight size={13} />
        </a>
      </div>
      <div className={css.soft + " space-y-4"}>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p>
            截至 <span className="font-mono-num">{filing.period_end}</span>
          </p>
          <span className={css.caption}>单季 · 美国通用会计准则</span>
        </div>
        <div className="flex flex-wrap justify-between gap-4">
          <div>
            <p className={css.caption}>营收 · 百万美元</p>
            <b className={"font-mono-num " + css.metric}>{millions(filing.revenue)}</b>
            {row.revenue_yoy != null && (
              <p className={tone(row.revenue_yoy)}>
                同比 <span className="font-mono-num">{fmtPct(row.revenue_yoy)}</span>
              </p>
            )}
          </div>
          <div>
            <p className={css.caption}>净利润 · 百万美元</p>
            <b className={"font-mono-num " + css.metric}>{millions(filing.net_income)}</b>
          </div>
          <div>
            <p className={css.caption}>摊薄每股收益 · 美元</p>
            <b className={"font-mono-num " + css.metric}>{fmtPrice(filing.eps_diluted)}</b>
            {row.earnings_change != null && (
              <p className={tone(row.earnings_change)}>
                同比差额{" "}
                <span className="font-mono-num">
                  {row.earnings_change > 0 ? "+" : ""}
                  {fmtPrice(row.earnings_change)}
                </span>
              </p>
            )}
          </div>
        </div>
        <p className={css.caption}>
          {row.previous_id
            ? "按上年同季可见原件对照，未对拆股作额外调整。"
            : "缺可比的上年同季原件，暂不算同比。"}
        </p>
      </div>
      <div className={css.stream}>
        <i />
        <div>
          <p className="mb-1 font-semibold">文件受理 · {marketTime[row.window.session]}</p>
          <p className="font-mono-num">美东 {easternStamp(filing.accepted_et)}</p>
          <p className="font-mono-num text-ink2">北京 {beijing(filing.accepted_et)}</p>
          <p className={css.caption}>受理前可能已有其他公开消息。</p>
        </div>
      </div>
      <div className={css.stream}>
        <i />
        <div>
          <p className="mb-3 font-semibold">价格与期权窗口</p>
          <WindowFacts sample={row.window} />
        </div>
      </div>
      <Link href={stocks("studies", filing.symbol, "", filing.accession)} className={css.action}>
        {history ? "离开回看，按这份披露写判断" : "按这份披露写判断"}
      </Link>
    </section>
  );
}

function Current({ data }: { data: ApiResults }) {
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <b>预告日历</b>
        <Link href={stocks("studies", data.issuer.symbol) + "&new=plan"} className={css.tap}>
          记财报计划
        </Link>
      </div>
      {!data.forecast.length ? (
        <p className="text-ink2">暂无可核对的披露预告。</p>
      ) : (
        data.forecast.map((row, i) => (
          <div key={row.date + i} className={css.soft}>
            <b className="font-mono-num">
              {row.date} · 美东 {row.hour === "amc" ? "盘后" : row.hour === "bmo" ? "盘前" : "时段待核"}
            </b>
            <p>
              预期每股收益 <span className="font-mono-num">{fmtPrice(row.eps_estimate)}</span>
            </p>
            {row.revenue_estimate != null && (
              <p>
                预期营收 <span className="font-mono-num">{row.revenue_estimate.toLocaleString("zh-CN")}</span>
              </p>
            )}
            <p className={css.caption}>日期可能变更。预期值按来源原数展示，币种和口径待核。</p>
          </div>
        ))
      )}
      <div className="space-y-2 pt-3">
        <b>最近修订的季度表</b>
        <p className={css.caption}>可能包含后续重述和拆股调整。回看历史时自动收起。</p>
        {!data.revised.length && <p className="text-ink2">暂无已核对主体和期间的修订表。</p>}
        {data.revised.map((row) => (
          <details key={row.period_end} className="py-1">
            <summary className="cursor-pointer font-mono-num">
              {row.fiscal_year} {row.fiscal_period} · {row.period_end}
            </summary>
            <div className="font-mono-num pl-4 text-ink2">
              <p>
                最近申报 {row.filing_date} · {row.currency || "币种待核"}
              </p>
              <p>营收 {millions(row.revenue)} 百万</p>
              <p>净利润 {millions(row.net_income)} 百万</p>
              <p>摊薄每股收益 {fmtPrice(row.eps_diluted)}</p>
            </div>
          </details>
        ))}
      </div>
    </div>
  );
}

type Props = {
  pool: ApiUsUniverseSymbolItem[];
  symbol?: string;
  loading: boolean;
  cutoff: string | null;
  chosen: string;
};
export function FinancialView({ pool, symbol, loading, cutoff, chosen }: Props) {
  const router = useRouter();
  const at = beijingInstant(cutoff ?? "");
  const invalid = cutoff !== null && (!at || Number(at.slice(0, 4)) < 1900 || Date.parse(at) > Date.now());
  const [local, setLocal] = useState(at ? (cutoff ?? "") : "");
  const visit = (id: string, when = at, filing = "") =>
    router.push(filingPage(id, when, filing), { scroll: false });
  const [error, setError] = useState("");
  const [expanded, setExpanded] = useState(invalid);
  const selected = useRef<HTMLButtonElement>(null);
  const open = useTerminalStore((s) => s.setActiveView);
  const pick = useTerminalStore((s) => s.setUsSelectedSymbol);
  const q = useQuery({
    queryKey: ["us", "financials", symbol, at, chosen],
    retry: false,
    enabled: !!symbol && !invalid,
    staleTime: 300_000,
    queryFn: ({ signal }) => request<ApiResults>(filingRequest(symbol || "", at, chosen), { signal }),
  });
  const data = invalid ? undefined : q.data;
  const report = chosen ? data?.releases.find((r) => r.release.accession === chosen) : data?.releases[0];
  useEffect(() => {
    const node = selected.current,
      section = node?.parentElement;
    if (!node || !section || section.scrollWidth <= section.clientWidth) return;
    section.scrollLeft += node.getBoundingClientRect().left - section.getBoundingClientRect().left;
  }, [report]);
  if (!symbol)
    return (
      <div className={css.surface}>
        {loading ? "正在核对核心池…" : "未取得可用核心标的。"}{" "}
        <Link href={stocks("directory")} className={css.tap}>
          查证券目录
        </Link>
      </div>
    );
  return (
    <div className={css.body + " " + css.railGrid}>
      <aside className={css.aside + " space-y-3"}>
        <div className="flex items-center gap-2">
          <div className="relative min-w-0 flex-1">
            <select
              aria-label="财报标的"
              value={symbol}
              className={css.field + " appearance-none pr-8 font-semibold"}
              disabled={invalid}
              onChange={(e) => visit(e.target.value)}
            >
              {pool.map((item) => (
                <option key={item.symbol} value={item.symbol}>
                  {item.symbol} · {item.name_cn}
                </option>
              ))}
            </select>
            <ChevronDown className="pointer-events-none absolute right-2 top-2 text-ink2" size={17} />
          </div>
          <button
            className={css.tap + " md:!hidden"}
            aria-expanded={expanded}
            aria-controls="filing-cutoff"
            onClick={() => setExpanded(!expanded)}
          >
            <CalendarClock size={14} />
            {expanded ? "收起" : at ? "改时间" : "回看"}
          </button>
          {cutoff !== null && !expanded && (
            <button className={css.quiet + " md:!hidden"} onClick={() => visit(symbol, "")}>
              返回当前
            </button>
          )}
        </div>
        <form
          id="filing-cutoff"
          className={expanded ? "space-y-2" : "hidden space-y-2 md:block"}
          onSubmit={(e) => {
            e.preventDefault();
            const next = beijingInstant(local);
            if (!next || Number(next.slice(0, 4)) < 1900 || Date.parse(next) > Date.now()) {
              setError("请选择已经过去的时间");
              return;
            }
            setError("");
            visit(symbol, next);
          }}
        >
          <label className="flex items-center gap-2 text-ink2" htmlFor="financial-time">
            <CalendarClock size={14} />
            按北京时间回看
          </label>
          <input
            type="datetime-local"
            required
            id="financial-time"
            step="1"
            value={local}
            className={css.field + " font-mono-num"}
            onChange={(e) => setLocal(e.target.value)}
          />
          <div className="flex gap-2">
            <button className={css.tap}>回到当时</button>
            {cutoff !== null && (
              <button type="button" className={css.quiet} onClick={() => visit(symbol, "")}>
                返回当前
              </button>
            )}
          </div>
          {error && (
            <p role="alert" className="text-gold">
              {error}
            </p>
          )}
        </form>
        <div className={css.periods} aria-label="可见财季">
          {data?.releases.map((row) => (
            <button
              key={row.release.accession}
              className={css.pick}
              ref={row === report ? selected : null}
              aria-pressed={row === report}
              onClick={() => visit(symbol, at, row.release.accession)}
            >
              <div>
                <b>{fiscal(row)}</b>
                <p className={"font-mono-num " + css.caption}>
                  {easternStamp(row.release.accepted_et).slice(0, 10)} · {marketTime[row.window.session]}
                </p>
              </div>
            </button>
          ))}
        </div>
        <p className={css.caption + " hidden md:block"}>
          按原文受理时刻排序，展示最近 12 份已收录附件及链接指定的可见原件。
        </p>
      </aside>
      <div className={css.surface + " space-y-3"}>
        {at && !invalid && (
          <p className="font-mono-num text-gold">
            截至北京 {beijing(at)} · 仅核对已公开的原件与当时已收盘的日档
          </p>
        )}
        {data?.fallback && <p className="text-gold">扩展资料未通过核对，当前查阅内置原件。</p>}
        {invalid ? (
          <p role="alert" className="text-gold">
            回看时刻无效，请重新选取已过去的北京时间。
          </p>
        ) : q.isError ? (
          <button className={css.tap} onClick={() => void q.refetch()}>
            <RefreshCw size={14} />
            读取失败，重试
          </button>
        ) : q.isPending ? (
          <p role="status">正在核对原文和收盘记录…</p>
        ) : report ? (
          <Exhibit row={report} history={!!at} />
        ) : chosen ? (
          <p>
            截至所选时间，没有这份披露的可见原件。
            <button className={css.tap} onClick={() => visit(symbol)}>
              查看同期其他披露
            </button>
          </p>
        ) : (
          <p>截至所选时间，暂无匹配的业绩附件。</p>
        )}
        {data?.issuer.cik && (
          <a href={issuerUrl(data.issuer.cik)} target="_blank" rel="noreferrer" className={css.quiet}>
            查全部公开披露 <ArrowUpRight size={12} />
          </a>
        )}
      </div>
      <aside className={css.rail + " space-y-6"}>
        {data && !at && <Current data={data} />}
        <div className="space-y-2">
          <p className={css.caption}>
            {cutoff !== null ? "离开历史窗口后查看当前资料" : "继续研究 " + symbol}
          </p>
          <div className="flex flex-wrap gap-2">
            <Link className={css.tap} href={stocks("chart", symbol)}>
              正股行情
            </Link>
            <button
              className={css.tap}
              onClick={() => {
                pick(symbol);
                open("us_options");
              }}
            >
              期权链
            </button>
            <Link className={css.tap} href={stocks("world", symbol)}>
              产业映射
            </Link>
            <Link className={css.tap} href={stocks("studies", symbol)}>
              个人计划
            </Link>
            <Link className={css.tap} href={"/us/review?account=actual&symbol=" + encodeURIComponent(symbol)}>
              个人成交
            </Link>
          </div>
        </div>
      </aside>
    </div>
  );
}
