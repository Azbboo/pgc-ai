"use client";

import Link from "next/link";
import { useState } from "react";
import { Compass, Flame, MessageSquare, Sparkles } from "lucide-react";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import type { AgentPickItem, AgentRawIntelItem } from "@/types/tradingAgent";
import { gradeCls, gradeTitle, shortCode } from "./warRoomFormat";

const FEED_FILTERS = [
  { id: "ALL", label: "全部" },
  { id: "FLASH", label: "快讯" },
  { id: "ANNOUNCEMENT", label: "公告" },
  { id: "OVERSEAS", label: "海外" },
  { id: "LHB", label: "龙虎榜" },
];

interface WarRoomLeadsPaneProps {
  picks: AgentPickItem[];
  feedItems: AgentRawIntelItem[];
  feedCat: string;
  loading: boolean;
  selectedSymbol: string;
  onChangeFeedCat: (cat: string) => void;
  onSelectPick: (pick: AgentPickItem) => void;
  onAskAboutPick: (pick: AgentPickItem) => void;
  onAskAboutCatalyst: (item: AgentRawIntelItem) => void;
}

export function WarRoomLeadsPane({
  picks,
  feedItems,
  feedCat,
  loading,
  selectedSymbol,
  onChangeFeedCat,
  onSelectPick,
  onAskAboutPick,
  onAskAboutCatalyst,
}: WarRoomLeadsPaneProps) {
  const [tab, setTab] = useState<"picks" | "feed">("picks");

  return (
    <section className="flex min-h-0 flex-col border-r border-hairline bg-rail lg:col-span-3">
      {/* Compact Two-Tab Switcher */}
      <div className="flex items-center justify-between gap-1 border-b border-hairline bg-panel px-2.5 py-2">
        <div className="flex items-center gap-1 rounded-lg border border-hairline bg-subtle p-0.5 text-[11px]">
          <button
            type="button"
            onClick={() => setTab("picks")}
            className={`inline-flex items-center gap-1 rounded-md px-2 py-1 font-semibold transition-colors ${
              tab === "picks" ? "bg-panel text-optic shadow-sm" : "text-ink2 hover:text-ink1"
            }`}
          >
            <Sparkles className="h-3 w-3" />
            今日精选
            <span className="font-mono-num text-[10px] opacity-80">({picks.length})</span>
          </button>
          <button
            type="button"
            onClick={() => setTab("feed")}
            className={`inline-flex items-center gap-1 rounded-md px-2 py-1 font-semibold transition-colors ${
              tab === "feed" ? "bg-panel text-optic shadow-sm" : "text-ink2 hover:text-ink1"
            }`}
          >
            <Flame className="h-3 w-3" />
            催化快讯
            <span className="font-mono-num text-[10px] opacity-80">({feedItems.length})</span>
          </button>
        </div>
      </div>

      {tab === "picks" ? (
        <div className="min-h-0 flex-1 space-y-1.5 overflow-y-auto p-2.5">
          {picks.length === 0 ? (
            <div className="rounded-lg border border-hairline bg-panel p-4 text-center text-[11px] text-ink2">
              {loading ? "正在加载今日精选标的..." : "今日暂无精选标的，可在中间直接输入题材让参谋现场筛选。"}
            </div>
          ) : (
            picks.map((p) => {
              const isSelected = selectedSymbol.toUpperCase() === p.symbol.toUpperCase();
              const px = Number(p.quant_facts.price ?? 0);
              const pct = Number(p.quant_facts.pct_chg ?? 0);
              return (
                <div
                  key={p.pick_id}
                  onClick={() => onSelectPick(p)}
                  className={`group cursor-pointer rounded-xl border p-2.5 transition-colors ${
                    isSelected
                      ? "border-optic bg-panel shadow-sm ring-1 ring-optic/25"
                      : "border-hairline bg-panel/80 hover:border-optic/50"
                  }`}
                >
                  <div className="flex items-center justify-between gap-1.5">
                    <div className="flex min-w-0 items-center gap-1.5">
                      <span
                        className={`shrink-0 rounded border px-1.5 py-0.5 text-[10px] font-bold ${gradeCls(p.grade)}`}
                      >
                        {gradeTitle(p.grade)}
                      </span>
                      <span className="truncate text-xs font-bold text-ink1">{p.name}</span>
                      <span className="font-mono-num shrink-0 text-[10.5px] text-ink2">
                        {shortCode(p.symbol)}
                      </span>
                    </div>
                    <div className="font-mono-num shrink-0 text-right text-[11px]">
                      {px > 0 && <span className="mr-1 font-semibold text-ink1">{fmtPrice(px)}</span>}
                      <span className={pct >= 0 ? "font-bold text-up" : "font-bold text-down"}>
                        {fmtPct(pct)}
                      </span>
                    </div>
                  </div>

                  <p className="mt-1 line-clamp-2 text-[11px] leading-snug text-ink2">
                    {p.conviction_summary}
                  </p>

                  <div className="mt-2 flex items-center justify-between gap-1.5 border-t border-hairline/70 pt-1.5 text-[10px]">
                    <div className="font-mono-num flex items-center gap-2 text-ink2">
                      <span>
                        低吸 <strong className="text-gold">{fmtPrice(p.strike_low)}</strong>
                      </span>
                      <span>
                        止损 <strong className="text-down">{fmtPrice(p.stop_price)}</strong>
                      </span>
                    </div>
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        onAskAboutPick(p);
                      }}
                      className="inline-flex items-center gap-1 rounded border border-optic/40 bg-optic/10 px-1.5 py-0.5 font-semibold text-optic transition-colors hover:bg-optic hover:text-slate-950"
                    >
                      <MessageSquare className="h-2.5 w-2.5" />
                      问参谋
                    </button>
                  </div>
                </div>
              );
            })
          )}
        </div>
      ) : (
        <div className="flex min-h-0 flex-1 flex-col">
          <div className="flex flex-wrap gap-1 border-b border-hairline px-2.5 py-1.5">
            {FEED_FILTERS.map((f) => (
              <button
                key={f.id}
                type="button"
                onClick={() => onChangeFeedCat(f.id)}
                className={`rounded px-2 py-0.5 text-[10.5px] transition-colors ${
                  feedCat === f.id
                    ? "bg-optic/15 font-semibold text-optic"
                    : "bg-subtle text-ink2 hover:text-ink1"
                }`}
              >
                {f.label}
              </button>
            ))}
          </div>
          <div className="min-h-0 flex-1 space-y-1.5 overflow-y-auto p-2.5">
            {feedItems.length === 0 ? (
              <div className="rounded-lg border border-hairline bg-panel p-4 text-center text-[11px] text-ink2">
                {loading ? "正在聚合最新市场催化..." : "暂无符合条件的催化快讯"}
              </div>
            ) : (
              feedItems.map((item) => (
                <div
                  key={item.item_id}
                  onClick={() => onAskAboutCatalyst(item)}
                  title="点击一键发给参谋深挖受益标的"
                  className="group cursor-pointer rounded-lg border border-hairline bg-panel p-2.5 transition-colors hover:border-optic/60"
                >
                  <div className="mb-1 flex items-center justify-between gap-1 text-[10px]">
                    <span className="rounded bg-subtle px-1.5 py-0.5 font-medium text-ink2">
                      {item.source_name}
                    </span>
                    <span className="text-optic opacity-80 group-hover:opacity-100">点此深挖 ➔</span>
                  </div>
                  <div className="line-clamp-2 text-[11.5px] font-semibold leading-snug text-ink1">
                    {item.title}
                  </div>
                  {(item.themes.length > 0 || item.atlas_tracks.length > 0) && (
                    <div className="mt-1.5 flex flex-wrap items-center gap-1">
                      {item.themes.slice(0, 2).map((t) => (
                        <span key={t} className="rounded bg-optic/10 px-1.5 py-0.5 text-[10px] text-optic">
                          {t}
                        </span>
                      ))}
                      {item.atlas_tracks[0] && (
                        <Link
                          href={`/atlas?track=${encodeURIComponent(item.atlas_tracks[0])}`}
                          onClick={(e) => e.stopPropagation()}
                          className="inline-flex items-center gap-0.5 rounded bg-gold/15 px-1.5 py-0.5 text-[10px] text-gold hover:underline"
                        >
                          <Compass className="h-2.5 w-2.5" />
                          产业全景
                        </Link>
                      )}
                    </div>
                  )}
                </div>
              ))
            )}
          </div>
        </div>
      )}
    </section>
  );
}
