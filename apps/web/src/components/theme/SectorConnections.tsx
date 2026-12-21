"use client";

import { useEffect, useRef, useState } from "react";
import { useInfiniteQuery } from "@tanstack/react-query";
import Link from "next/link";
import { ArrowUpRight, ChevronRight, Search, X } from "lucide-react";
import { request } from "@/lib/httpClient";
import { ChainHypothesis } from "./ChainHypothesis";
import { researchHref, withFilters } from "./discoveryRoute";
import {
  detailHref,
  formatTime,
  scopeOf,
  sectorLabels,
  type ConnectionPage,
  type Relation,
  type SectorRef,
} from "./decisionFacts";
import type { SectorLevelKey } from "@/lib/sectorResonanceApi";

function useDebouncedValue(value: string) {
  const [query, setQuery] = useState(value);
  useEffect(() => {
    const timer = window.setTimeout(() => setQuery(value), value ? 180 : 0);
    return () => window.clearTimeout(timer);
  }, [value]);
  return query;
}

type Category = SectorLevelKey | "";
const tabs: Category[] = ["", "CONCEPT", "INDUSTRY", "SUPER"];
const sourceLabels: Record<string, string> = { theme: "题材成分", mapped: "板块成分", directory: "行业名录" };

function research(ref: SectorRef, symbol: string) {
  return researchHref(
    "theme",
    symbol,
    ref.trade_date,
    ref.sector_name + " · 板块与事件",
    ref.sector_code,
    ref.level
  );
}

type ChipProps = { context: SectorRef; names: Record<string, string>; symbols: string[] };
function Stocks({ context, names, symbols }: ChipProps) {
  return (
    <div className="flex flex-wrap gap-1.5">
      {symbols.map((symbol) => (
        <Link
          className="inline-flex min-h-8 items-center gap-1 rounded-subtle bg-panel px-2 text-[11px] hover:text-optic"
          aria-label={"研究" + names[symbol]}
          key={symbol}
          href={research(context, symbol)}
        >
          {names[symbol]} <span className="font-mono-num text-ink2">{symbol.slice(0, 6)}</span>
          <ArrowUpRight size={12} />
        </Link>
      ))}
    </div>
  );
}

function Related({
  item,
  focus,
  page,
  jump,
  showEvent,
}: {
  item: Relation;
  focus: SectorRef;
  page: ConnectionPage;
  jump: (item: Relation) => void;
  showEvent: (index: number) => void;
}) {
  const source = sourceLabels[item.source] ?? "分类记录";
  const label = sectorLabels[item.level];
  const evidence = item.mentions.filter((m) => page.events[m.event]);
  return (
    <article className="rounded-card bg-subtle/60 p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <button
          type="button"
          onClick={() => jump(item)}
          className="inline-flex min-h-8 items-center gap-1 hover:text-optic"
          aria-label={"查看" + label + item.name + "的关联"}
        >
          <b className="text-[13px]">{item.name}</b>
          <span className="text-[11px] text-ink2">{label}</span>
          <ChevronRight size={14} />
        </button>
        {item.covered >= 5 ? (
          <Link
            className="inline-flex min-h-8 items-center gap-1 text-optic"
            aria-label={"查看" + item.name + "走势与成分股"}
            href={detailHref(item.level, item.code, focus.trade_date)}
          >
            走势与成分股
            <ArrowUpRight size={13} />
          </Link>
        ) : (
          <span className="text-[11px] text-ink2">行情不足 5 只</span>
        )}
      </div>
      <div className="mb-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-ink2">
        <span className="font-mono-num">
          {item.overlap ? "共同 " + item.overlap + " / " + item.total + " 只" : "无共同成分"}
        </span>
        <span>
          {source} · <time className="font-mono-num">{item.date ?? focus.trade_date}</time>
        </span>
        {evidence.length > 0 && (
          <button type="button" onClick={() => showEvent(evidence[0].event)} className="text-optic">
            关联消息 {evidence.length} 条
          </button>
        )}
      </div>
      {!!item.examples.length && <Stocks context={focus} names={page.examples} symbols={item.examples} />}
      {item.path && <ChainHypothesis path={item.path} />}
    </article>
  );
}

function Browser({ focus, jump }: { focus: SectorRef; jump: (item: Relation) => void }) {
  const [category, setCategory] = useState<Category>("");
  const [input, setInput] = useState("");
  const [active, setActive] = useState(0);
  const events = useRef<HTMLDetailsElement>(null);
  const q = useDebouncedValue(input.trim());
  const result = useInfiniteQuery({
    queryKey: ["theme", "connections", focus.trade_date, focus.level, focus.sector_code, category, q],
    initialPageParam: 0,
    queryFn: ({ signal, pageParam }) =>
      request<ConnectionPage>(
        withFilters("/themes/connections", { ...scopeOf(focus), q, category, offset: pageParam }),
        { signal }
      ),
    getNextPageParam: (page) =>
      page.has_more && page.related.length ? page.offset + page.related.length : undefined,
    staleTime: 60_000,
    retry: false,
  });
  const page = result.data?.pages[0];
  const latest = page?.events[active] ?? page?.events[0];
  const pending = result.isPending || input.trim() !== q;
  function showEvent(index: number) {
    setActive(index);
    if (events.current) {
      events.current.open = true;
      events.current.scrollIntoView({ block: "nearest" });
      events.current.querySelector("summary")?.focus({ preventScroll: true });
    }
  }

  return (
    <div className="mt-3 space-y-3">
      {page && latest ? (
        <details ref={events} className="rounded-subtle bg-optic/[.06] p-3">
          <summary className="cursor-pointer leading-5 text-optic">
            收盘前 72 小时 · 关联消息 {page.events.length} 条
          </summary>
          <div className="mb-2 flex flex-wrap items-center gap-1">
            {page.events.map((event, i) => (
              <button
                key={i}
                type="button"
                aria-pressed={event === latest}
                aria-label={"第" + (i + 1) + "条消息"}
                className="font-mono-num min-h-8 min-w-8 rounded-subtle text-ink2 aria-pressed:bg-panel aria-pressed:text-optic"
                onClick={() => setActive(i)}
              >
                {i + 1}
              </button>
            ))}
          </div>
          <article className="space-y-2 leading-5">
            {latest.url ? (
              <a href={latest.url} target="_blank" rel="noreferrer" className="text-optic">
                {latest.title} ↗
              </a>
            ) : (
              <b>{latest.title}</b>
            )}
            <p className="text-[11px] text-ink2">
              {latest.source || "公开消息"} · {latest.basis}
              <br />
              公开 <time className="font-mono-num">{formatTime(latest.published)}</time> · 收录{" "}
              <time className="font-mono-num">{formatTime(latest.first_seen)}</time>
            </p>
            <Stocks context={focus} names={page.examples} symbols={latest.symbols} />
            {!!latest.symbols.length && (
              <div className="flex flex-wrap gap-x-3 text-[11px] text-ink2">
                {latest.symbols.map((s) => (
                  <button
                    type="button"
                    key={s}
                    className="min-h-8 text-optic"
                    onClick={() => {
                      setInput(s);
                      setCategory("");
                    }}
                  >
                    查{page.examples[s]}的其他方向
                  </button>
                ))}
              </div>
            )}
          </article>
        </details>
      ) : (
        page && (
          <p className="text-[11px] leading-5 text-ink2">
            收盘前 72 小时内没有可核对发布时间和收录时间的关联消息。
          </p>
        )
      )}
      <div className="flex items-center gap-2 rounded-subtle bg-subtle px-3 focus-within:ring-1 focus-within:ring-optic">
        <Search aria-hidden size={14} className="shrink-0 text-ink2" />
        <input
          type="search"
          className="h-10 min-w-0 flex-1 bg-transparent text-xs outline-none"
          aria-label="查关联板块或共同成分股"
          maxLength={64}
          placeholder="查板块、共同成分股或代码"
          value={input}
          onChange={(e) => setInput(e.target.value)}
        />
        {!!input && (
          <button
            type="button"
            aria-label="清除关联搜索"
            className="grid size-8 place-items-center"
            onClick={() => setInput("")}
          >
            <X size={14} />
          </button>
        )}
      </div>
      <div className="flex flex-wrap items-center gap-1" role="group" aria-label="关联分类">
        {tabs.map((tab) => (
          <button
            type="button"
            key={tab}
            className="min-h-8 rounded-subtle px-2 text-ink2 aria-pressed:bg-optic/10 aria-pressed:text-optic"
            aria-pressed={category === tab}
            onClick={() => setCategory(tab)}
          >
            {tab ? sectorLabels[tab] : "全部"}
            {page && (
              <span className="font-mono-num ml-1">
                {tab
                  ? page.connection_counts[tab]
                  : Object.values(page.connection_counts).reduce((a, b) => a + b, 0)}
              </span>
            )}
          </button>
        ))}
      </div>
      <p className="text-[11px] leading-5 text-ink2">
        共同成分按当日两侧名录核对，每个方向最多列 4 只。产业链环节由名称推测。
      </p>
      {pending ? (
        <p role="status">正在核对当日名录…</p>
      ) : (
        <>
          {result.data?.pages.map((p) =>
            p.related.map((r) => (
              <Related
                key={r.level + "/" + r.code}
                item={r}
                focus={focus}
                page={p}
                jump={jump}
                showEvent={showEvent}
              />
            ))
          )}
          {page?.connection_total === 0 && <p>暂无匹配的关联方向。</p>}
          {result.isError ? (
            <button
              type="button"
              onClick={() => void (result.isFetchNextPageError ? result.fetchNextPage() : result.refetch())}
              className="min-h-9 text-optic"
            >
              关联资料读取失败，重试
            </button>
          ) : (
            result.hasNextPage && (
              <button
                type="button"
                className="h-10 w-full rounded-subtle bg-subtle text-optic"
                disabled={result.isFetchingNextPage}
                onClick={() => void result.fetchNextPage()}
              >
                {result.isFetchingNextPage ? "正在核对…" : "查看更多方向"}
              </button>
            )
          )}
        </>
      )}
    </div>
  );
}

export function SectorConnections({ data }: { data: SectorRef }) {
  const [trail, setTrail] = useState<SectorRef[]>([data]);
  const focus = trail.at(-1)!;
  const marker = useRef<HTMLElement>(null);
  useEffect(() => {
    const box = marker.current;
    if (box?.parentElement) box.parentElement.scrollTop = 0;
    box?.querySelector("button[aria-current]")?.scrollIntoView({ inline: "nearest", block: "nearest" });
  }, [focus]);
  function jump(item: Relation) {
    const i = trail.findIndex((t) => t.sector_code === item.code && t.level === item.level);
    setTrail(
      i < 0
        ? [
            ...trail,
            {
              level: item.level,
              sector_code: item.code,
              sector_name: item.name,
              trade_date: data.trade_date,
            },
          ]
        : trail.slice(0, i + 1)
    );
  }
  return (
    <>
      <nav aria-label="板块关联路径" ref={marker} className="flex items-center gap-1 overflow-auto">
        {trail.map((t, i) => (
          <button
            type="button"
            key={t.level + "/" + t.sector_code}
            aria-current={t === focus ? "location" : undefined}
            className="inline-flex h-9 shrink-0 items-center gap-1 font-medium text-ink2 aria-[current=location]:text-optic"
            onClick={() => setTrail(trail.slice(0, i + 1))}
          >
            {i > 0 && <ChevronRight size={13} />}
            {t.sector_name} · {sectorLabels[t.level]}
          </button>
        ))}
      </nav>
      <Browser key={focus.level + "/" + focus.sector_code} focus={focus} jump={jump} />
    </>
  );
}
