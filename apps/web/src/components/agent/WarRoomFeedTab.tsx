"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { Compass, Flame, MessageSquare, Search, Sparkles, X } from "lucide-react";
import type { QuickViewQueueContext } from "@/stores/slices/navigationSlice";
import type { AgentCatalystItem, AgentRawIntelItem } from "@/types/tradingAgent";
import { catalystStrengthMeta, formatFeedTime, shortCode } from "./warRoomFormat";

const FEED_FILTERS = [
  { id: "ALL", label: "全部" },
  { id: "FLASH", label: "快讯" },
  { id: "ANNOUNCEMENT", label: "公告" },
  { id: "OVERSEAS", label: "海外" },
  { id: "LHB", label: "龙虎榜" },
];

interface WarRoomFeedTabProps {
  feedItems: AgentRawIntelItem[];
  feedCat: string;
  catalysts: AgentCatalystItem[];
  loading: boolean;
  onChangeFeedCat: (cat: string) => void;
  onAskAboutFeedItem: (item: AgentRawIntelItem) => void;
  onAskAboutCatalyst: (cat: AgentCatalystItem) => void;
  onAskGeneralPrompt: (prompt: string) => void;
  onInspectStock: (symbol: string, queueCtx?: QuickViewQueueContext) => void;
  onJumpWatchChart: (symbol: string) => void;
}

export function WarRoomFeedTab({
  feedItems,
  feedCat,
  catalysts,
  loading,
  onChangeFeedCat,
  onAskAboutFeedItem,
  onAskAboutCatalyst,
  onAskGeneralPrompt,
  onInspectStock,
  onJumpWatchChart: _onJumpWatchChart,
}: WarRoomFeedTabProps) {
  const [keyword, setKeyword] = useState("");

  const filteredFeed = useMemo(() => {
    const q = keyword.trim().toLowerCase();
    if (!q) return feedItems;
    return feedItems.filter(
      (item) =>
        item.title.toLowerCase().includes(q) ||
        item.summary.toLowerCase().includes(q) ||
        item.source_name.toLowerCase().includes(q) ||
        item.themes.some((t) => t.toLowerCase().includes(q)) ||
        item.symbols.some((s) => s.toLowerCase().includes(q))
    );
  }, [feedItems, keyword]);

  return (
    <div className="grid min-h-0 flex-1 grid-cols-1 overflow-hidden lg:grid-cols-12">
      {/* Left 7 Cols: Wide Telegraph News Timeline */}
      <section className="flex min-h-0 flex-col border-r border-hairline bg-canvas lg:col-span-7">
        <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-hairline bg-panel px-4 py-2.5">
          <div className="flex flex-wrap items-center gap-1.5">
            {FEED_FILTERS.map((f) => (
              <button
                key={f.id}
                type="button"
                onClick={() => onChangeFeedCat(f.id)}
                className={`rounded-md border px-2.5 py-1 text-[11px] font-semibold transition-colors ${
                  feedCat === f.id
                    ? "border-optic/55 bg-optic/15 text-optic"
                    : "border-hairline bg-subtle text-ink2 hover:text-ink1"
                }`}
              >
                {f.label}
              </button>
            ))}
          </div>

          <div className="relative w-52">
            <Search className="pointer-events-none absolute left-2.5 top-1.5 h-3.5 w-3.5 text-ink2" />
            <input
              type="text"
              value={keyword}
              onChange={(e) => setKeyword(e.target.value)}
              placeholder="搜快讯关键词、题材或代码"
              className="w-full rounded-md border border-hairline bg-subtle py-1 pl-8 pr-7 text-[11px] text-ink1 placeholder:text-ink2 focus:border-optic focus:outline-none"
            />
            {keyword && (
              <button
                type="button"
                onClick={() => setKeyword("")}
                className="absolute right-2 top-1.5 text-ink2 hover:text-ink1"
                aria-label="清空搜索"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            )}
          </div>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto">
          {filteredFeed.length === 0 ? (
            <div className="p-8 text-center text-xs text-ink2">
              {loading
                ? "正在聚合最新市场催化快讯..."
                : keyword
                ? "未找到匹配该关键词的快讯，试试清空搜索词"
                : "当前分类暂无催化快讯"}
            </div>
          ) : (
            <div className="divide-y divide-hairline/70">
              {filteredFeed.map((item) => {
                const timeStr = formatFeedTime(item.published_at, item.trade_date);
                const isMajor = item.importance_score >= 80;
                return (
                  <article
                    key={item.item_id}
                    className="group flex gap-3.5 px-4 py-3 transition-colors hover:bg-panel/60"
                  >
                    <div className="font-mono-num w-12 shrink-0 pt-0.5 text-[11px] text-ink2">
                      {timeStr}
                    </div>

                    <div className="min-w-0 flex-1 space-y-1.5">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="rounded bg-subtle px-1.5 py-0.5 text-[10px] font-medium text-ink2">
                            {item.source_name}
                          </span>
                          {isMajor && (
                            <span className="rounded border border-up/45 bg-up/15 px-1.5 py-0.5 text-[10px] font-bold text-up">
                              重磅催化
                            </span>
                          )}
                        </div>
                        <button
                          type="button"
                          onClick={() => onAskAboutFeedItem(item)}
                          className="inline-flex shrink-0 items-center gap-1 rounded border border-optic/40 bg-optic/10 px-2 py-0.5 text-[10.5px] font-semibold text-optic transition-colors hover:bg-optic hover:text-slate-950"
                        >
                          <MessageSquare className="h-3 w-3" />
                          问参谋深挖
                        </button>
                      </div>

                      <h3 className="text-[13px] font-semibold leading-snug text-ink1">
                        {item.title}
                      </h3>

                      {item.summary && item.summary !== item.title && (
                        <p className="line-clamp-2 text-[11.5px] leading-relaxed text-ink2">
                          {item.summary}
                        </p>
                      )}

                      {(item.themes.length > 0 ||
                        item.symbols.length > 0 ||
                        item.atlas_tracks.length > 0) && (
                        <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
                          {item.themes.slice(0, 3).map((t) => (
                            <span
                              key={t}
                              className="rounded bg-optic/10 px-1.5 py-0.5 text-[10px] text-optic"
                            >
                              {t}
                            </span>
                          ))}
                          {item.symbols.slice(0, 4).map((sym) => (
                            <button
                              key={sym}
                              type="button"
                              onClick={() =>
                                onInspectStock(sym, {
                                  title: `${item.source_name || "催化快讯"} 关联股`,
                                  items: item.symbols.map((s) => ({ symbol: s, name: shortCode(s) })),
                                })
                              }
                              className="font-mono-num rounded border border-hairline bg-subtle px-1.5 py-0.5 text-[10px] text-ink1 hover:border-optic hover:text-optic"
                              title="点击原地查看个股K线与情报详情"
                            >
                              {shortCode(sym)}
                            </button>
                          ))}
                          {item.atlas_tracks[0] && (
                            <Link
                              href={`/atlas?track=${encodeURIComponent(item.atlas_tracks[0])}`}
                              className="inline-flex items-center gap-0.5 rounded bg-gold/15 px-1.5 py-0.5 text-[10px] font-semibold text-gold hover:underline"
                            >
                              <Compass className="h-2.5 w-2.5" />
                              产业全景
                            </Link>
                          )}
                        </div>
                      )}
                    </div>
                  </article>
                );
              })}
            </div>
          )}
        </div>
      </section>

      {/* Right 5 Cols: Clustered Mainline Catalysts */}
      <section className="flex min-h-0 flex-col bg-rail lg:col-span-5">
        <div className="flex shrink-0 items-center justify-between border-b border-hairline bg-panel px-4 py-2.5">
          <div className="flex items-center gap-1.5 text-xs font-bold text-ink1">
            <Flame className="h-4 w-4 text-up" />
            今日主线催化聚类
          </div>
          <span className="font-mono-num text-[11px] text-ink2">{catalysts.length} 条主线</span>
        </div>

        <div className="min-h-0 flex-1 space-y-2.5 overflow-y-auto p-3.5">
          {catalysts.length === 0 ? (
            <div className="space-y-3 rounded-2xl border border-hairline bg-panel p-5 text-center">
              <div className="text-xs font-bold text-ink1">暂无结构化主线聚类</div>
              <p className="text-[11.5px] leading-relaxed text-ink2">
                盘前定调与盘后剧本会自动把碎片电报聚合成主线催化，现在也可以直接让参谋帮你梳理。
              </p>
              <button
                type="button"
                onClick={() =>
                  onAskGeneralPrompt("请结合最新市场快讯，帮我提炼今日最强 3 条催化主线及核心受益股")
                }
                className="inline-flex items-center gap-1.5 rounded-lg bg-optic px-3 py-1.5 text-xs font-bold text-slate-950 hover:opacity-90"
              >
                <Sparkles className="h-3.5 w-3.5" />
                让参谋梳理今日主线
              </button>
            </div>
          ) : (
            catalysts.map((cat) => {
              const sMeta = catalystStrengthMeta(cat.strength);
              return (
                <div
                  key={cat.catalyst_id}
                  className="space-y-2 rounded-xl border border-hairline bg-panel p-3.5"
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-1.5">
                      <span
                        className={`rounded border px-1.5 py-0.5 text-[10px] font-bold ${sMeta.cls}`}
                      >
                        {sMeta.label}
                      </span>
                      {cat.event_type && (
                        <span className="rounded bg-subtle px-1.5 py-0.5 text-[10px] text-ink2">
                          {cat.event_type}
                        </span>
                      )}
                    </div>
                    <button
                      type="button"
                      onClick={() => onAskAboutCatalyst(cat)}
                      className="inline-flex items-center gap-1 rounded border border-optic/45 bg-optic/10 px-2 py-0.5 text-[10.5px] font-semibold text-optic hover:bg-optic hover:text-slate-950"
                    >
                      <MessageSquare className="h-3 w-3" />
                      筛受益股
                    </button>
                  </div>

                  <h4 className="text-[13px] font-bold leading-snug text-ink1">{cat.title}</h4>
                  {cat.summary && (
                    <p className="text-[11.5px] leading-relaxed text-ink2">{cat.summary}</p>
                  )}

                  {(cat.themes.length > 0 || cat.atlas_track_key) && (
                    <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
                      {cat.themes.map((t) => (
                        <span
                          key={t}
                          className="rounded bg-subtle px-1.5 py-0.5 text-[10px] text-ink2"
                        >
                          {t}
                        </span>
                      ))}
                      {cat.atlas_track_key && (
                        <Link
                          href={`/atlas?track=${encodeURIComponent(cat.atlas_track_key)}${
                            cat.atlas_part_id
                              ? `&part=${encodeURIComponent(cat.atlas_part_id)}`
                              : ""
                          }`}
                          className="inline-flex items-center gap-1 rounded bg-gold/15 px-1.5 py-0.5 text-[10px] font-semibold text-gold hover:underline"
                        >
                          <Compass className="h-2.5 w-2.5" />
                          产业全景
                        </Link>
                      )}
                    </div>
                  )}
                </div>
              );
            })
          )}
        </div>
      </section>
    </div>
  );
}
