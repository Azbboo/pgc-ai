"use client";

import { useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { ArrowUpRight, ChevronRight, RefreshCw, Search } from "lucide-react";
import type { ApiDossier, ApiAsset } from "@pgc-ai/api-contract";
import { request } from "@/lib/httpClient";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import { detailHref } from "@/components/theme/decisionFacts";
import { easternStamp } from "../usSession";
import { beijing, stocks, tone } from "./links";
import { EventCompare } from "./EventCompare";
import { DomesticResponse } from "./WindowFacts";
import css from "./StockResearch.module.css";

const kinds = { cooperation: "已披露合作", secondary: "第三方披露", indirect: "间接推测" };
const regions = { china: "境内指数", us: "美股与相关基金", macro: "汇率、商品与海外指数" };
const localZone: Record<string, string> = {
  "America/New_York": "美东",
  "Asia/Shanghai": "北京",
  "Asia/Hong_Kong": "香港",
  "Asia/Tokyo": "东京",
};

function Board() {
  const world = useQuery({
    queryKey: ["markets", "world"],
    retry: false,
    staleTime: 180000,
    queryFn: ({ signal }) => request<ApiAsset[]>("/markets/world", { signal }),
  });
  const [all, setAll] = useState(false);
  const prices = (world.data ?? []).filter((i) => !!i.day);
  const show = all ? (world.data ?? []) : prices;
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-1">
        <b className="mr-auto">各地收盘</b>
        <button className={css.quiet} aria-pressed={all} onClick={() => setAll(!all)}>
          {all ? "只看有资料" : "查看缺口 " + ((world.data?.length ?? 0) - prices.length)}
        </button>
        <button
          className={css.quiet}
          disabled={world.isFetching}
          onClick={() => void world.refetch()}
          aria-label="刷新全球观察"
        >
          <RefreshCw size={14} className={world.isFetching ? "animate-spin" : ""} />
        </button>
      </div>
      {world.isError && <p className="text-gold">暂未取得收盘资料，请刷新。</p>}
      {world.isPending && <p role="status">核对各地收盘…</p>}
      {world.data && !show.length && <p className="text-ink2">暂无可核对的收盘档案，可展开查看覆盖缺口。</p>}
      {(Object.keys(regions) as ApiAsset["group"][]).map((group) => {
        const rows = show.filter((i) => i.group === group);
        return (
          rows.length > 0 && (
            <div key={group}>
              <p className={"px-2 pb-1 " + css.caption}>{regions[group]}</p>
              {rows.map((item) => {
                const content = (
                  <>
                    <div className="min-w-0 flex-1">
                      <span>{item.label}</span>
                      <p className={css.caption}>
                        {localZone[item.timezone]}{" "}
                        <span className="font-mono-num">{item.day ?? "缺收盘数据"}</span>
                      </p>
                    </div>
                    <div className="font-mono-num text-right">
                      <div>
                        {item.price != null ? fmtPrice(item.price, item.symbol === "USDCNH" ? 4 : 2) : "—"}
                      </div>
                      {item.pct != null && <div className={tone(item.pct)}>{fmtPct(item.pct)}</div>}
                    </div>
                    {item.eligible && <ChevronRight size={13} className="shrink-0 text-ink2" />}
                  </>
                );
                const title = [item.symbol, item.unit, item.source, item.at && "发布或收盘时间 " + item.at]
                  .filter(Boolean)
                  .join(" · ");
                if (item.eligible)
                  return (
                    <Link
                      href={stocks("chart", item.symbol)}
                      key={item.symbol}
                      className={css.pick}
                      title={title}
                    >
                      {content}
                    </Link>
                  );
                if (item.url)
                  return (
                    <a
                      key={item.symbol}
                      className={css.pick}
                      title={title}
                      target="_blank"
                      rel="noreferrer"
                      href={item.url}
                    >
                      {content}
                      <ArrowUpRight size={13} />
                    </a>
                  );
                return (
                  <div key={item.symbol} className="flex items-center gap-2 px-2 py-2" title={title}>
                    {content}
                  </div>
                );
              })}
            </div>
          )
        );
      })}
      <p className={css.caption}>
        本地日档，各市场日期可能不同。美股基金价格以美元计，基金与所跟踪资产可能存在偏差。
      </p>
    </div>
  );
}

function Trace({ entry }: { entry: ApiDossier }) {
  const { link, us_name, available } = entry;
  return (
    <div className={css.chain}>
      <Link href={stocks(available ? "financials" : "directory", link.us)} className="text-center">
        <b className="block font-mono-num text-xl text-optic">{link.us}</b>
        {us_name}
      </Link>
      <div className={css.trace}>
        <svg aria-hidden="true" viewBox="0 0 180 60" preserveAspectRatio="none">
          <path d="M0 30 C40 30 60 4 90 4 S140 30 180 30 M0 30 C48 30 48 56 90 56 S130 30 180 30" />
          <circle cx="0" cy="30" r="3" />
          <circle cx="180" cy="30" r="3" />
        </svg>
        <span>{link.stage}</span>
      </div>
      <Link href={"/?symbol=" + link.cn} className="text-center">
        <b className="block text-base">{link.name}</b>
        <span className="font-mono-num text-ink2">{link.cn}</span>
      </Link>
    </div>
  );
}

function Evidence({ entry }: { entry: ApiDossier }) {
  const { link, catalyst: event, related } = entry;
  return (
    <div className="space-y-4">
      <Trace entry={entry} />
      <div className={css.soft + " space-y-2"}>
        <p className="flex flex-wrap items-center justify-between gap-2">
          <b>{kinds[link.relation]}</b>
          <span className="font-mono-num text-ink2">{link.day}</span>
        </p>
        <p>{link.fact}</p>
        <p className="text-ink2">{link.limit}</p>
        <a
          className="inline-flex items-center gap-1 text-optic"
          target="_blank"
          rel="noreferrer"
          href={link.url}
        >
          {link.source}
          <ArrowUpRight size={14} />
        </a>
      </div>
      {event && (
        <>
          <div className={css.stream}>
            <i />
            <div className="space-y-1">
              <a
                className="inline-flex items-center gap-1 font-semibold hover:text-optic"
                href={event.source_url}
                rel="noreferrer"
                target="_blank"
              >
                {event.caption}
                <ArrowUpRight size={14} />
              </a>
              <p className="font-mono-num">美东 {easternStamp(event.accepted)} 受理</p>
              <p className="font-mono-num text-ink2">北京 {beijing(event.accepted)}</p>
            </div>
          </div>
          <div className={css.stream}>
            <i />
            <div className="space-y-2">
              <b>对应交易日 · {link.name}</b>
              <DomesticResponse value={event.response} />
              <p className={css.caption}>只核对同日价格表现，其他因素也会影响涨跌。</p>
            </div>
          </div>
        </>
      )}
      <div className="flex flex-wrap gap-2">
        {event && (
          <Link className={css.action} href={stocks("studies", link.us, link.cn, event.accession)}>
            记录这次影响
          </Link>
        )}
        <Link className={css.tap} href={stocks("studies", link.us, link.cn)}>
          个人判断与核验
        </Link>
        <Link className={css.tap} href={stocks("world", link.us)}>
          从美股查
        </Link>
        <Link className={css.tap} href={stocks("world", "", link.cn)}>
          从个股反查
        </Link>
      </div>
      {!!event?.series?.length && (
        <EventCompare name={link.name} series={event.series} day={event.response.day} />
      )}
      {related.length > 0 && (
        <div className="space-y-2">
          <p className={css.caption}>个股所属板块 · 按各自最近成分日期</p>
          <div className="flex flex-wrap gap-2">
            {related.map((r) =>
              r.level === "SUPER" ? (
                <span className={css.quiet} key={r.level + r.code}>
                  {r.label} · {r.day}
                </span>
              ) : (
                <Link
                  key={r.level + r.code}
                  className={css.tap}
                  title={r.code + " · " + r.day}
                  href={detailHref(r.level, r.code, r.day)}
                >
                  {r.level === "CONCEPT" ? "题材" : "行业"} · {r.label}
                  <ArrowUpRight size={12} />
                </Link>
              )
            )}
          </div>
        </div>
      )}
    </div>
  );
}

export function WorldView({ us, cn }: { us: string; cn: string }) {
  const router = useRouter();
  const [filter, setFilter] = useState("");
  const [focus, setFocus] = useState("");
  const paths = useQuery({
    queryKey: ["markets", "links", us, cn],
    retry: false,
    staleTime: 60_000,
    queryFn: ({ signal }) =>
      request<ApiDossier[]>("/markets/links?" + new URLSearchParams({ us, cn }), { signal }),
  });
  const rows = (paths.data ?? []).filter(({ link, us_name }) =>
    [link.cn, link.name, link.stage, link.us, us_name].some((word) =>
      word.toLowerCase().includes(filter.trim().toLowerCase())
    )
  );
  const selected = rows.find(({ link }) => link.us + link.cn === focus) ?? rows[0];
  return (
    <div className={css.body + " " + css.railGrid}>
      <aside className={css.aside + " space-y-3 max-md:max-h-[35dvh] max-md:!overflow-y-auto"}>
        <label className={css.field + " flex items-center gap-2"}>
          <Search size={15} className="shrink-0 text-ink2" />
          <input
            aria-label="查找产业关联"
            placeholder="公司、代码、产业环节"
            className="flex-1 bg-transparent outline-none"
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
          />
        </label>
        {(us || cn) && (
          <div className="flex flex-wrap items-center gap-1 px-1">
            <span className="font-mono-num text-optic">
              {us} {cn}
            </span>
            <Link className={css.quiet} onClick={() => setFilter("")} href={stocks("world")}>
              查看全部
            </Link>
          </div>
        )}
        {paths.isError ? (
          <button className={css.tap} onClick={() => void paths.refetch()}>
            重试查产业关联
          </button>
        ) : paths.isPending ? (
          <p>查找可核对的产业关系…</p>
        ) : (
          <div>
            {rows.map((entry) => (
              <button
                key={entry.link.us + entry.link.cn}
                aria-pressed={entry === selected}
                className={css.pick}
                onClick={() => setFocus(entry.link.us + entry.link.cn)}
              >
                <div className="min-w-0 flex-1">
                  <b>
                    {entry.us_name} · {entry.link.name}
                  </b>
                  <p className={css.caption}>{entry.link.stage}</p>
                </div>
                <span className={css.caption}>{kinds[entry.link.relation]}</span>
              </button>
            ))}
          </div>
        )}
        <button className={css.tap} onClick={() => router.push(stocks("studies", us, cn) + "&new=event")}>
          记录其他事件
        </button>
      </aside>
      <section className={css.surface}>
        {selected ? (
          <Evidence entry={selected} />
        ) : (
          !paths.isPending && (
            <div className="space-y-3">
              <p>目前没有能对应双方代码和原文的关联。可另记个人假设，等披露后再核实。</p>
              <button
                className={css.tap}
                onClick={() => {
                  setFilter("");
                  router.push(stocks("world"));
                }}
              >
                查看所有已收录关联
              </button>
            </div>
          )
        )}
      </section>
      <aside className={css.rail}>
        <Board />
      </aside>
    </div>
  );
}
