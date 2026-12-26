"use client";

import Link from "next/link";
import { BriefingEvidence } from "./BriefingEvidence";
import { useScrollPlace } from "@/hooks/useScrollPlace";
import { ExternalLink, Compass, Flame, MessageSquare, Search, X } from "lucide-react";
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
  onSwitch: (tab: "kol" | "feed") => void;
  day?: string;
  keyword: string;
  failed: boolean;
  setKeyword: (keyword: string) => void;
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
  day,
  onSwitch,
  keyword,
  setKeyword,
  failed,
}: WarRoomFeedTabProps) {
  const { element: list } = useScrollPlace("intel/feed/" + feedCat + "/" + keyword.trim());
  const { element: themes } = useScrollPlace("intel/feed/themes");

  return (
    <div className="pgc-section-row grid min-h-0 flex-1 grid-cols-1 lg:grid-cols-12 lg:overflow-hidden">
      {/* Left 7 Cols: Wide Telegraph News Timeline */}
      <section className="pgc-surface flex min-h-0 flex-col lg:col-span-7">
        <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 px-3 py-2.5">
          <div className="flex flex-wrap items-center gap-1.5">
            {FEED_FILTERS.map((f) => (
              <button
                key={f.id}
                type="button"
                aria-pressed={feedCat === f.id}
                onClick={() => onChangeFeedCat(f.id)}
                className={`rounded-subtle px-2.5 py-2 text-xs font-semibold transition-colors ${
                  feedCat === f.id
                    ? "border-optic/55 bg-optic/15 text-optic"
                    : "border-hairline bg-subtle text-ink2 hover:text-ink1"
                }`}
              >
                {f.label}
              </button>
            ))}
          </div>

          <div className="relative w-full sm:w-52">
            <Search className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-ink2" />
            <input
              type="text"
              value={keyword}
              onChange={(e) => setKeyword(e.target.value)}
              maxLength={80}
              aria-label="搜索快讯"
              placeholder="搜快讯关键词、题材或代码"
              className="w-full rounded-subtle bg-subtle py-2 pl-8 pr-7 text-xs text-ink1 placeholder:text-ink2 focus:border-optic focus:outline-none"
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

        <div ref={list} className="min-h-0 flex-1 overflow-y-auto max-lg:max-h-[56dvh]">
          {feedItems.length === 0 ? (
            <div
              role="status"
              className="flex flex-col items-center gap-3 px-6 py-8 text-center text-xs text-ink2"
            >
              <Search size={22} aria-hidden className="text-optic" />
              <strong className="text-sm font-semibold text-ink1">
                {loading
                  ? "正在检索快讯…"
                  : failed
                    ? "暂时无法核对快讯"
                    : keyword.trim()
                      ? "没有找到匹配的快讯"
                      : feedCat === "ALL"
                        ? "还没有可展示的快讯"
                        : "该分类还没有快讯"}
              </strong>
              {!loading &&
                !failed &&
                (keyword || feedCat !== "ALL" ? (
                  <button
                    className="desk-button bg-subtle"
                    onClick={() => {
                      setKeyword("");
                      onChangeFeedCat("ALL");
                    }}
                  >
                    清除筛选，查看全部
                  </button>
                ) : (
                  <p className="leading-6">可先查看已收录的个股资料，或从当日行情寻找线索。</p>
                ))}
              {!loading && (
                <div className="flex flex-wrap justify-center gap-2">
                  <Link href="/theme" className="desk-button !text-optic">
                    板块行情
                  </Link>
                  <Link href="/" className="desk-button">
                    实盘看盘
                  </Link>
                </div>
              )}
            </div>
          ) : (
            <div className="space-y-1.5 px-2 pb-3">
              {feedItems.map((item) => {
                const timeStr = formatFeedTime(item.published_at, item.trade_date);
                const href = /^https?:\/\/[^\s/]+/i.test(item.url || "") ? item.url : "";
                const dated = !!item.published_at && timeStr.includes(":");
                const date = (dated ? item.published_at.slice(0, 10) : item.trade_date).slice(5, 10);
                const isMajor = item.importance_score >= 80;
                return (
                  <article
                    key={item.item_id}
                    className="group flex gap-2.5 rounded-subtle bg-rail px-3 py-3 transition-colors hover:bg-subtle"
                  >
                    <div className="font-mono-num w-12 shrink-0 pt-0.5 text-[11px] text-ink2">
                      <time title={dated ? "发布时间 · 北京时间" : "记录日期，发布时间待核"}>
                        {date || "待核"}
                        {dated && <b className="block text-xs text-ink1">{timeStr}</b>}
                      </time>
                    </div>

                    <div className="min-w-0 flex-1 space-y-1.5">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="rounded-subtle bg-subtle px-1.5 py-0.5 text-[10px] font-medium text-ink2">
                            {item.source_name}
                          </span>
                          {href && (
                            <a
                              href={href}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="inline-flex min-h-7 items-center gap-1 rounded-subtle px-2 text-xs text-optic hover:bg-subtle"
                            >
                              原文 <ExternalLink size={12} />
                            </a>
                          )}
                          {isMajor && (
                            <span className="rounded-subtle border border-up/45 bg-up/15 px-1.5 py-0.5 text-[10px] font-bold text-up">
                              重磅催化
                            </span>
                          )}
                        </div>
                        <button
                          type="button"
                          onClick={() => onAskAboutFeedItem(item)}
                          className="inline-flex shrink-0 items-center gap-1 rounded-subtle border border-optic/40 bg-optic/10 px-2 py-0.5 text-[11px] font-semibold text-optic transition-colors hover:bg-optic hover:text-[var(--control-ink)]"
                        >
                          <MessageSquare className="h-3 w-3" />
                          交给参谋核对
                        </button>
                      </div>

                      <h3 className="text-[13px] font-semibold leading-snug text-ink1">{item.title}</h3>

                      {item.summary && item.summary !== item.title && (
                        <p className="line-clamp-2 text-[12px] leading-relaxed text-ink2">{item.summary}</p>
                      )}

                      {(item.themes.length > 0 ||
                        item.symbols.length > 0 ||
                        item.atlas_tracks.length > 0) && (
                        <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
                          {item.themes.slice(0, 3).map((t) => (
                            <span
                              key={t}
                              className="rounded-subtle bg-optic/10 px-1.5 py-0.5 text-[10px] text-optic"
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
                              className="font-mono-num rounded-subtle border border-hairline bg-subtle px-1.5 py-0.5 text-[10px] text-ink1 hover:border-optic hover:text-optic"
                              title="点击原地查看个股K线与情报详情"
                            >
                              {shortCode(sym)}
                            </button>
                          ))}
                          {item.atlas_tracks[0] && (
                            <Link
                              href={`/theme?panel=atlas&track=${encodeURIComponent(item.atlas_tracks[0])}`}
                              className="inline-flex items-center gap-0.5 rounded-subtle bg-gold/15 px-1.5 py-0.5 text-[10px] font-semibold text-gold hover:underline"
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
      <section className="pgc-surface flex min-h-0 flex-col lg:col-span-5">
        {catalysts.length > 0 && (
          <div className="flex shrink-0 items-center justify-between px-4 py-2.5">
            <div className="flex items-center gap-1.5 text-xs font-bold text-ink1">
              <Flame className="h-4 w-4 text-up" />
              相关主线
            </div>
            <span className="font-mono-num text-[11px] text-ink2">{catalysts.length} 条主线</span>
          </div>
        )}

        <div
          ref={themes}
          className={"min-h-0 flex-1 space-y-2.5 overflow-y-auto" + (catalysts.length ? " p-3.5" : "")}
        >
          {catalysts.length === 0 ? (
            <BriefingEvidence
              day={day}
              feed
              onInspect={onInspectStock}
              onSwitch={onSwitch}
              onAsk={onAskGeneralPrompt}
            />
          ) : (
            catalysts.map((cat) => {
              const sMeta = catalystStrengthMeta(cat.strength);
              return (
                <div
                  key={cat.catalyst_id}
                  className="space-y-2 rounded-subtle border border-hairline bg-panel p-3.5"
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-1.5">
                      <span className={`rounded-subtle border px-1.5 py-0.5 text-[10px] font-bold ${sMeta.cls}`}>
                        {sMeta.label}
                      </span>
                      {cat.event_type && (
                        <span className="rounded-subtle bg-subtle px-1.5 py-0.5 text-[10px] text-ink2">
                          {cat.event_type}
                        </span>
                      )}
                    </div>
                    <button
                      type="button"
                      onClick={() => onAskAboutCatalyst(cat)}
                      className="inline-flex items-center gap-1 rounded-subtle border border-optic/45 bg-optic/10 px-2 py-0.5 text-[11px] font-semibold text-optic hover:bg-optic hover:text-[var(--control-ink)]"
                    >
                      <MessageSquare className="h-3 w-3" />
                      筛受益股
                    </button>
                  </div>

                  <h4 className="text-[13px] font-bold leading-snug text-ink1">{cat.title}</h4>
                  {cat.summary && <p className="text-[12px] leading-relaxed text-ink2">{cat.summary}</p>}

                  {(cat.themes.length > 0 || cat.atlas_track_key) && (
                    <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
                      {cat.themes.map((t) => (
                        <span key={t} className="rounded-subtle bg-subtle px-1.5 py-0.5 text-[10px] text-ink2">
                          {t}
                        </span>
                      ))}
                      {cat.atlas_track_key && (
                        <Link
                          href={`/theme?panel=atlas&track=${encodeURIComponent(cat.atlas_track_key)}${
                            cat.atlas_part_id ? `&part=${encodeURIComponent(cat.atlas_part_id)}` : ""
                          }`}
                          className="inline-flex items-center gap-1 rounded-subtle bg-gold/15 px-1.5 py-0.5 text-[10px] font-semibold text-gold hover:underline"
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
