"use client";

import { useState } from "react";
import { useInfiniteQuery } from "@tanstack/react-query";
import { ArrowLeft, ChevronRight, Moon, Sun } from "lucide-react";
import { request } from "@/lib/httpClient";
import { Entry } from "./AlertEntry";
import { AwayCoverage } from "./AwayCoverage";
import { type Coverage, type InboxItem, type Market, useMember } from "./memberAlerts";
import { NightReview, type NightCoverage } from "./NightWatch";

import type { components } from "@pgc-ai/api-contract";
type Schema = components["schemas"];
type AbsenceWindow = Schema["AbsenceWindow"];
type Index = Schema["AbsencePage"];
type Detail = Omit<Schema["AbsenceDetail"], "items" | "coverage"> & {
  items: InboxItem[];
  coverage: Coverage | NightCoverage | null;
};
type Props = { market: Market; open: (item: InboxItem) => void; back: () => void };
const beijing = new Intl.DateTimeFormat("zh-CN", {
  timeZone: "Asia/Shanghai",
  hourCycle: "h23",
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
});

function Period({ row }: { row: AbsenceWindow }) {
  const from = beijing.format(new Date(row.start));
  const to = row.end ? beijing.format(new Date(row.end)) : "离席中";
  return (
    <time className="block font-mono-num text-ink1" dateTime={row.start}>
      {from} — {to.slice(0, 10) === from.slice(0, 10) ? to.slice(11) : to}
    </time>
  );
}

export function AbsenceArchive({ market, open, back }: Props) {
  const { token, user, enabled } = useMember();
  const [selected, setSelected] = useState<AbsenceWindow>();
  const list = useInfiniteQuery({
    queryKey: ["member-inbox", user, market, "absences"],
    enabled,
    retry: false,
    gcTime: 0,
    initialPageParam: 0,
    queryFn: ({ signal, pageParam }) =>
      request<Index>("/monitor/absences?market=" + market + (pageParam ? "&before=" + pageParam : ""), {
        token,
        signal,
      }),
    getNextPageParam: (p) => p.before ?? undefined,
  });
  const rows = list.data?.pages.flatMap((p) => p.items) ?? [];
  const Icon = market === "US" ? Moon : Sun;
  return (
    <div className="space-y-3 text-xs leading-5">
      <div className="flex flex-wrap items-center justify-between gap-1">
        <button
          className="desk-button !text-optic"
          onClick={() => (selected ? setSelected(undefined) : back())}
        >
          <ArrowLeft size={14} />
          {selected ? "往次回顾" : "返回个人提醒"}
        </button>
        <span className="text-ink2">{market === "US" ? "美股" : "A 股"} · 北京时间</span>
      </div>
      {selected ? (
        <PastWindow row={selected} market={market} open={open} key={selected.revision} />
      ) : (
        <>
          {list.isPending && <p role="status">正在读取往次记录…</p>}
          {list.isError && (
            <button className="desk-button" onClick={() => void list.refetch()}>
              暂时无法读取，重试
            </button>
          )}
          {list.isSuccess && rows.length === 0 && (
            <p className="rounded-xl bg-subtle p-3 text-ink2">
              {list.hasNextPage
                ? "这段时间未结束离席盯盘。"
                : "暂无已结束的离席记录。点「我回来了」后可在这里回看。"}
            </p>
          )}
          {rows.map((row) => (
            <button
              className="flex w-full items-center gap-2 rounded-2xl bg-subtle p-3 text-left hover:bg-optic/10"
              key={row.revision}
              onClick={() => setSelected(row)}
            >
              <Icon size={16} className="shrink-0 text-optic" />
              <span className="min-w-0 flex-1">
                <Period row={row} />
                <span className="text-ink2">
                  {row.size == null ? "早期记录" : row.size ? "启用 " + row.size + " 条规则" : "仅离席静音"}
                </span>
              </span>
              <ChevronRight size={14} className="shrink-0 text-ink2" />
            </button>
          ))}
          {list.hasNextPage && (
            <button
              className="desk-button w-full"
              disabled={list.isFetching}
              onClick={() => void list.fetchNextPage()}
            >
              更早的离席记录
            </button>
          )}
        </>
      )}
    </div>
  );
}

function PastWindow({ market, row, open }: Omit<Props, "back"> & { row: AbsenceWindow }) {
  const { token, user, enabled } = useMember();
  const history = useInfiniteQuery({
    queryKey: ["member-inbox", user, market, "absences", row.revision],
    enabled,
    retry: false,
    gcTime: 0,
    initialPageParam: "",
    queryFn: ({ signal, pageParam }) =>
      request<Detail>(
        "/monitor/absences/" + row.revision + "?market=" + market + (pageParam ? "&cursor=" + pageParam : ""),
        { token, signal }
      ),
    getNextPageParam: (p) => p.cursor ?? undefined,
  });
  const page = history.data?.pages[0];
  const events = Array.from(
    new Map(history.data?.pages.flatMap((p) => p.items.map((r) => [r.id, r] as const)) ?? []).values()
  );
  const proof = page?.coverage;
  return (
    <section aria-label="离席历史明细" className="space-y-3">
      <div className="space-y-1 rounded-2xl bg-optic/10 p-3">
        <Period row={row} />
        {page && (
          <p className="text-optic">
            离席期间共 <b className="font-mono-num">{page.away_total}</b> 组提醒
          </p>
        )}
        <p className="text-ink2">检查范围以返回时的记录为准。点提醒可前往当前页面核对。</p>
      </div>
      {history.isPending && <p role="status">正在读取检查记录…</p>}
      {history.isError && (
        <button className="desk-button" onClick={() => void history.refetch()}>
          读取记录失败，重新核对
        </button>
      )}
      {page &&
        (!proof ? (
          <p className="text-gold">未保存当时的检查范围。</p>
        ) : "minutes" in proof ? (
          <AwayCoverage coverage={proof} />
        ) : (
          <NightReview d={proof} />
        ))}
      {page && !events.length && (
        <p className="text-ink2">没有可核实的触发。缺少有效行情时无法判断条件是否满足。</p>
      )}
      {events.map((item) => (
        <Entry key={item.id} item={item} open={open} />
      ))}
      {history.hasNextPage && (
        <button
          className="desk-button w-full"
          disabled={history.isFetching}
          onClick={() => void history.fetchNextPage()}
        >
          更多提醒
        </button>
      )}
    </section>
  );
}
