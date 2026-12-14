"use client";

import { composing } from "@/lib/composition";
import { useState } from "react";
import { useSheetField } from "@/hooks/useSheetField";
import { useScrollPlace } from "@/hooks/useScrollPlace";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import type { ApiIssuerArchive, ApiIssuer } from "@pgc-ai/api-contract";
import { ArrowUpRight, ChevronLeft, ChevronRight, Search, X } from "lucide-react";
import { useGuestAuthGate } from "@/hooks/useAuthRedirect";
import { fmtUsd } from "@/lib/usOptionsHelpers";
import { request } from "@/lib/httpClient";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { accessLabel, issuerUrl, stocks } from "./links";
import { useDirectory } from "./useDirectory";
import css from "./StockResearch.module.css";

function Archive({ issuer }: { issuer: ApiIssuer }) {
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const token = useAuthStore((s) => s.accessToken);
  const [load, setLoad] = useState(false);
  const login = useGuestAuthGate();
  const history = useQuery({
    queryKey: ["user", owner, "research-eod", issuer.symbol, issuer.cik],
    enabled: !!owner && !!token && load,
    retry: false,
    gcTime: 0,
    queryFn: ({ signal }) =>
      request<ApiIssuerArchive>(
        "/us/directory/" + encodeURIComponent(issuer.symbol) + "/history?cik=" + issuer.cik,
        { signal, token }
      ),
  });
  if (!owner || !token || owner === "user-demo-trader")
    return (
      <button className={css.tap} onClick={() => login("登录后可读取授权范围内的收盘资料")}>
        登录后查看收盘
      </button>
    );
  if (!load)
    return (
      <button className={css.tap} onClick={() => setLoad(true)}>
        读取收盘档案
      </button>
    );
  if (history.isError)
    return (
      <button className={css.tap} onClick={() => void history.refetch()}>
        授权或档案已变，重试
      </button>
    );
  if (!history.data) return <p>正在核对收盘资料…</p>;
  if (!history.data.history.length) return <p>暂无已收盘的本地日线。</p>;
  return (
    <details open className={css.soft}>
      <summary className="cursor-pointer">美东收盘 · 美元 · 最近 {history.data.history.length} 日</summary>
      <dl className="font-mono-num mt-2 grid grid-cols-1 gap-1 sm:grid-cols-2">
        {history.data.history
          .slice()
          .reverse()
          .map((row) => (
            <div key={row.day} className="flex justify-between gap-2 px-2 py-1">
              <dt className="text-ink2">{row.day}</dt>
              <dd>{fmtUsd(row.close)}</dd>
            </div>
          ))}
      </dl>
    </details>
  );
}

export function Identity({ item }: { item: ApiIssuer }) {
  const pick = useTerminalStore((s) => s.setUsSelectedSymbol);
  const open = useTerminalStore((s) => s.setActiveView);
  const core = item.access === "core";
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-baseline gap-3">
        <h1 className="font-mono-num text-2xl font-semibold">{item.symbol}</h1>
        {item.name_cn && <b className="text-lg">{item.name_cn}</b>}
        <span className="text-sm text-ink2">{item.name}</span>
      </div>
      <div className="flex flex-wrap gap-x-8 gap-y-3">
        <div>
          <div className={css.caption}>登记市场</div>
          {item.exchange || "未标注"}
        </div>
        <div>
          <div className={css.caption}>申报人编号</div>
          <span className="font-mono-num">{item.cik || "待核对"}</span>
        </div>
        {item.sector && (
          <div>
            <div className={css.caption}>行业或类别</div>
            {item.sector}
          </div>
        )}
        <div>
          <div className={css.caption}>当前范围</div>
          <span className="text-optic">{accessLabel[item.access]}</span>
        </div>
      </div>
      <div className="flex flex-wrap gap-2">
        {item.cik && (
          <a className={css.action} href={issuerUrl(item.cik)} target="_blank" rel="noreferrer">
            查公司披露 <ArrowUpRight size={14} />
          </a>
        )}
        {core && (
          <>
            <Link className={css.tap} href={stocks("chart", item.symbol)}>
              正股行情
            </Link>
            <Link className={css.tap} href={stocks("financials", item.symbol)}>
              财报研究
            </Link>
            <button
              className={css.tap}
              onClick={() => {
                pick(item.symbol);
                open("us_options");
              }}
            >
              查看期权链
            </button>
          </>
        )}
        <Link className={css.tap} href={stocks("world", item.symbol)}>
          查产业关联
        </Link>
        <Link className={css.tap} href={stocks("studies", item.symbol)}>
          记录假设
        </Link>
      </div>
      <p className="max-w-xl text-ink2">
        {core
          ? "已列入核心池，行情与合约以实际可用报价为准。"
          : item.access === "directory"
            ? "当前只提供目录和已有披露信息。此代码未开放行情、合约链或盯盘。"
            : "可按需读取授权收盘价。此代码未开放盘中报价、合约链或盯盘。"}
      </p>
      {item.access === "eod" && <Archive key={item.symbol} issuer={item} />}
    </div>
  );
}

export function DirectoryView({ initial }: { initial: string }) {
  const key = "us/directory/" + initial;
  const [q, input] = useSheetField(key + "/q", initial);
  const [offset, from] = useSheetField(key + "/offset", 0);
  const [selected, pick] = useSheetField(key + "/selected", initial);
  const limit = 30;
  const results = useDirectory(q, offset, limit);
  const data = results.data;
  const { element: list } = useScrollPlace(data ? [key, q, offset].join("/") : "");
  const current = data?.rows.find((row) => row.symbol === selected) ?? data?.rows[0];
  const change = (v: string) => {
    input(v);
    from(0);
    pick("");
  };
  function move(by: number) {
    const rows = data?.rows ?? [];
    if (!rows.length) return;
    const index = rows.findIndex((r) => r.symbol === current?.symbol);
    const next = Math.min(rows.length - 1, Math.max(0, index + by));
    pick(rows[next].symbol);
    list.current?.children[next]?.scrollIntoView({ block: "nearest" });
  }
  return (
    <div className={css.body}>
      <div className={css.stack + " " + css.compact}>
        <div className="flex items-center gap-2 p-3 pb-1">
          <label className={css.field + " flex items-center gap-2"}>
            <Search size={15} className="shrink-0 text-ink2" />
            <input
              aria-label="搜索证券目录"
              type="text"
              placeholder="代码、公司名、申报人编号"
              maxLength={80}
              className="flex-1 bg-transparent outline-none"
              value={q}
              onChange={(e) => change(e.target.value)}
              onKeyDown={(e) => {
                if (!composing(e.nativeEvent) && ["ArrowUp", "ArrowDown"].includes(e.key)) {
                  e.preventDefault();
                  move(e.key === "ArrowUp" ? -1 : 1);
                }
              }}
            />
            {q && (
              <button aria-label="清空目录搜索" onClick={() => change("")}>
                <X size={15} />
              </button>
            )}
          </label>
        </div>
        <div ref={list} aria-label="匹配的证券" className="desk-scroll min-h-0 flex-1 overflow-y-auto px-2">
          {data?.rows.map((item) => (
            <button
              data-us-preview={item.symbol}
              data-stock-access={item.access}
              data-stock-name={item.name_cn || item.name}
              key={item.symbol}
              aria-pressed={item === current}
              className={css.pick}
              onClick={() => pick(item.symbol)}
            >
              <div className="min-w-0 flex-1">
                <b className="font-mono-num text-sm">{item.symbol}</b>
                <p className="truncate text-ink2">{item.name_cn || item.name}</p>
              </div>
              <span className={css.caption}>{accessLabel[item.access]}</span>
            </button>
          ))}
        </div>
        <div className="flex items-center gap-1 p-2">
          <span className="font-mono-num mr-auto px-2 text-[11px] text-ink2">
            {data?.total ? offset + 1 + "–" + Math.min(offset + limit, data.total) + " / " + data.total : ""}
          </span>
          <button
            aria-label="目录上一页"
            className={css.quiet}
            disabled={!offset}
            onClick={() => from(offset - limit)}
          >
            <ChevronLeft size={15} />
          </button>
          <button
            aria-label="目录下一页"
            className={css.quiet}
            disabled={!data || offset + limit >= data.total}
            onClick={() => from(offset + limit)}
          >
            <ChevronRight size={15} />
          </button>
        </div>
      </div>
      <section className={css.surface + " flex flex-col gap-6"}>
        {results.waiting ? (
          <p role="status">正在查找…</p>
        ) : results.isError ? (
          <button className={css.tap} onClick={() => void results.refetch()}>
            未能读取目录，重试
          </button>
        ) : current ? (
          <Identity key={current.symbol} item={current} />
        ) : (
          <p role="status">没有匹配的证券。试试完整代码、英文名或十位申报人编号。</p>
        )}
        <div className="mt-auto space-y-2 text-ink2">
          <div className="flex flex-wrap items-center gap-2">
            快速查找
            {["TSM", "ASML", "BRK-B", "NVDA"].map((sym) => (
              <button className={css.tap + " font-mono-num"} key={sym} onClick={() => change(sym)}>
                {sym}
              </button>
            ))}
          </div>
          {data && (
            <p className="max-w-2xl">
              {data.source === "configured"
                ? "已配置目录"
                : data.source === "fallback"
                  ? "更新未通过核对，使用内置目录"
                  : "公开目录"}
              <span className="font-mono-num"> {data.size.toLocaleString("zh-CN")} </span>个代码 ·{" "}
              <span className="font-mono-num">{data.retrieved}</span> 取回。
              含场外和历史登记，可能存在变更或遗漏。查阅往期记录请核对当时的主体和证券代码。
            </p>
          )}
        </div>
      </section>
    </div>
  );
}
