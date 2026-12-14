"use client";

import { useQuery } from "@tanstack/react-query";
import { ArrowUpRight, ChevronRight, FileSearch, MessagesSquare, Radio } from "lucide-react";
import Link from "next/link";
import { api } from "@/lib/api";
import { fmtPct } from "@/lib/formatters";
import type { QuickViewQueueContext } from "@/stores/slices/navigationSlice";
import type { HotmoneyReviewPayload } from "@/types/review";

type Props = {
  day?: string;
  feed?: boolean;
  context?: boolean;
  onInspect: (symbol: string, queue?: QuickViewQueueContext) => void;
  onSwitch: (tab: "kol" | "feed") => void;
  onAsk: (text: string) => void;
};

function samples(report?: HotmoneyReviewPayload) {
  const themes = (report?.mainline_and_height?.mainlines ?? [])
    .filter((item) => item.roles.length > 0)
    .map((item) => ({
      name: item.theme_name,
      change: item.pct_chg,
      stocks: item.roles,
      note: Number.isFinite(item.zt_count) ? "涨停 " + item.zt_count + " 家" : "",
    }));
  const industry = (report?.industry_sample ?? []).map((item) => ({
    name: item.name,
    change: item.change,
    stocks: item.leaders,
    note: amount(item.rise) + " / " + amount(item.total) + " 家上涨",
  }));
  return { sectors: (themes.length ? themes : industry).slice(0, 4), fromTheme: themes.length > 0 };
}

function amount(value: number | null | undefined) {
  return value != null && Number.isFinite(value) ? value.toLocaleString("zh-CN") : "—";
}

/** An empty shortlist stays empty. These are observations, never substitute picks. */
export function BriefingEvidence({ day, onInspect, onSwitch, onAsk, feed, context }: Props) {
  const { data, isFetching, isError, refetch } = useQuery({
    queryKey: ["review", "cycle", day],
    queryFn: () => api.hotmoneyReview(day!),
    enabled: !!day,
    retry: false,
    staleTime: 60_000,
    refetchOnWindowFocus: false,
  });
  const report = day && data?.trade_date === day ? data : undefined;
  const header = report?.emotion_header;
  const m = header?.pulse_metrics;
  const ratio = m?.red_ratio_pct;
  const showRatio = ratio != null && Number.isFinite(ratio) && ratio >= 0 && ratio <= 100;
  const { sectors, fromTheme } = samples(report);
  const prompt = day
    ? "以 " +
      day +
      " 的盘面为起点，检查后续有哪些可以核对的板块和事件证据。逐条标明日期，没有可靠消息的标的请留空。"
    : "目前有哪些可以核对的市场事件？请标明日期、依据与尚未验证的影响。";
  return (
    <div className="space-y-3 p-3 text-xs leading-relaxed text-ink2">
      <div className="flex flex-wrap items-center justify-between gap-x-2 gap-y-1">
        <span>
          {context ? "核对入选当天的盘面" : feed ? "暂缺已核验事件，可先核对盘面" : "暂无通过核验的精选股"}
        </span>
        <button className="desk-button !text-optic" onClick={() => onAsk(prompt)}>
          查找事件依据 <ArrowUpRight size={14} />
        </button>
      </div>
      {isFetching && !report ? (
        <div className="space-y-3 motion-safe:animate-pulse" role="status">
          <span className="sr-only">正在读取同日复盘</span>
          {[0, 1, 2].map((n) => (
            <div key={n} className="h-16 rounded-[var(--subtle-radius)] border border-hairline bg-subtle" />
          ))}
        </div>
      ) : (
        <>
          {header && m && (
            <section
              data-mood={header.stage_key}
              className={`space-y-3 rounded-[var(--subtle-radius)] border border-l-[3px] border-line-strong bg-rail p-3.5 ${
                !header.stage_key || header.stage_key === "unknown" ? "border-l-gold" : "border-l-[rgb(var(--mood-rgb))]"
              }`}
            >
              <div className="flex flex-wrap items-center justify-between gap-1.5">
                <h3 className="text-base font-semibold text-ink1">{m.feel_tag}</h3>
                <span className="font-mono-num">{day} · 收盘观察</span>
              </div>
              <div className="flex min-h-8 items-center justify-between gap-4">
                <div className="min-w-0 flex-1">
                  <div className="flex justify-between gap-2 font-medium">
                    <span className="font-mono-num text-up">涨 {amount(m.up_count)}</span>
                    <span className="font-mono-num text-down">跌 {amount(m.down_count)}</span>
                  </div>
                  {showRatio && (
                    <div className="mt-1.5 flex h-1 overflow-hidden rounded-[2px]" aria-hidden>
                      <div className="bg-up" style={{ flex: ratio }} />
                      <div className="bg-down" style={{ flex: 100 - ratio }} />
                    </div>
                  )}
                </div>
                <span className="font-mono-num shrink-0">
                  涨跌停 <b className="text-up">{amount(m.zt_count)}</b> /{" "}
                  <b className="text-down">{amount(m.dt_count)}</b>
                </span>
              </div>
              <p>
                {header.inflection_tag}。
                {m.big_noodle_count != null && "冲高回落 " + amount(m.big_noodle_count) + " 家。"}
                {m.break_rate_pct == null && "炸板率缺记录。"}
              </p>
            </section>
          )}
          {!!sectors.length && (
            <section className="space-y-1">
              <div className="flex items-center justify-between">
                <h3 className="text-sm font-semibold text-ink1">{fromTheme ? "主线观察" : "行业表现"}</h3>
                <Link href={"/theme?day=" + day} className="desk-button">
                  看当日板块 <ChevronRight size={14} />
                </Link>
              </div>
              <p className="pb-1 text-[11px]">
                {fromTheme ? "所列为当日板块样本，点击查看行情。" : "当日题材资料不足，按行业展示涨跌样本。"}
              </p>
              {sectors.map((group) => {
                const queue = {
                  title: group.name + " · " + day,
                  items: group.stocks.map((s) => ({ symbol: s.symbol, name: s.name })),
                };
                return (
                  <div
                    key={group.name}
                    className="flex flex-wrap items-center gap-x-4 gap-y-1 rounded-[5px] border border-[color:color-mix(in_srgb,var(--line)_70%,transparent)] bg-subtle/45 px-3 py-2"
                  >
                    <div className="min-w-28 flex-1">
                      <div className="flex items-center gap-2">
                        <strong className="text-ink1">{group.name}</strong>
                        <b
                          className={
                            "font-mono-num " +
                            (group.change > 0 ? "text-up" : group.change < 0 ? "text-down" : "")
                          }
                        >
                          {Number.isFinite(group.change) ? fmtPct(group.change) : "—"}
                        </b>
                      </div>
                      <span className="font-mono-num text-[11px]">{group.note}</span>
                    </div>
                    <div className="flex flex-wrap gap-1" data-preview-list={queue.title}>
                      {group.stocks.slice(0, 2).map((stock) => (
                        <button
                          key={stock.symbol}
                          type="button"
                          data-preview-symbol={stock.symbol}
                          data-stock-name={stock.name}
                          data-preview-target
                          className="flex min-h-9 items-center gap-1.5 rounded-[5px] px-1.5 font-medium text-ink1 hover:bg-panel"
                          onClick={() => onInspect(stock.symbol, queue)}
                        >
                          {stock.name}
                          <ArrowUpRight size={12} className="text-ink2" />
                        </button>
                      ))}
                    </div>
                  </div>
                );
              })}
            </section>
          )}
          {!report && (
            <div className="rounded-[var(--subtle-radius)] border border-hairline bg-subtle p-3">
              {isError ? "同日复盘未能读取。" : "暂时没有可用的同日复盘，未推断板块强弱。"}
              {day && (
                <button className="desk-button" onClick={() => void refetch()}>
                  重试
                </button>
              )}
            </div>
          )}
        </>
      )}
      <div className="flex flex-wrap items-center gap-2">
        {!feed && (
          <button className="desk-button" onClick={() => onSwitch("feed")}>
            <Radio size={15} />
            催化快讯
          </button>
        )}
        <button className="desk-button" onClick={() => onSwitch("kol")}>
          <MessagesSquare size={15} />
          选手热议
        </button>
        <Link href="/screener" className="desk-button ml-auto">
          <FileSearch size={15} />
          查看筛选结果
        </Link>
      </div>
    </div>
  );
}
