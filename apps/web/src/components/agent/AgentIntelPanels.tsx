"use client";

import { useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { KolLeaderboardPanel } from "@/components/kol/KolLeaderboardPanel";
import { setFilters } from "@/components/theme/discoveryRoute";
import { useSheetField } from "@/hooks/useSheetField";
import { intelFeedQuery } from "@/lib/workspaceQueries";
import type { AgentBriefingsBundle } from "@/types/tradingAgent";
import { WarRoomFeedTab } from "./WarRoomFeedTab";
import { shortCode } from "./warRoomFormat";

interface AgentIntelPanelsProps {
  tab: "feed" | "kol";
  bundle?: AgentBriefingsBundle;
  bundleError: boolean;
  bundleLoading: boolean;
  onRefreshBundle: () => void;
  onAskPrompt: (prompt: string, symbol?: string, name?: string) => void;
  onInspectStock: (symbol: string) => void;
  onSwitchTab: (tab: "feed" | "kol") => void;
}

export function AgentIntelPanels({
  tab,
  bundle,
  bundleError,
  bundleLoading,
  onRefreshBundle,
  onAskPrompt,
  onInspectStock,
  onSwitchTab,
}: AgentIntelPanelsProps) {
  const params = useSearchParams();
  const [category, setCategory] = useSheetField("intel/category", "ALL");
  const q = params.get("q")?.slice(0, 80) ?? "";
  const [keyword, setKeyword] = useState(q);
  useEffect(() => setKeyword(q), [q]);
  const pending = keyword !== q;
  useEffect(() => {
    if (!pending) return;
    const timer = window.setTimeout(() => setFilters({ q: keyword }), 240);
    return () => window.clearTimeout(timer);
  }, [keyword, pending]);

  const feed = useQuery({
    ...intelFeedQuery(category, q.trim()),
    enabled: tab === "feed" && !pending,
    placeholderData: keepPreviousData,
  });

  if (tab === "kol") {
    return (
      <KolLeaderboardPanel
        onAskStock={(symbol, name, review) =>
          onAskPrompt(
            "请结合量价记录核对 " +
              (name || shortCode(symbol)) +
              " 的实盘点评，区分事实、观点与反证。\n" +
              review.slice(0, 540),
            symbol,
            name
          )
        }
      />
    );
  }

  const items =
    feed.data ??
    (q.trim()
      ? []
      : (bundle?.feed_preview ?? []).filter((item) => category === "ALL" || item.category === category));
  const loading = pending || feed.isFetching || bundleLoading;

  return (
    <>
      {(feed.isError || bundleError) && (
        <div role="status" className="flex justify-between bg-rail px-4 py-1 text-xs text-ink1">
          {feed.isError ? "快讯未能更新，仅展示已读取的消息。" : "相关主线暂时无法更新。"}
          <button
            type="button"
            className="desk-button"
            onClick={() => {
              void feed.refetch();
              onRefreshBundle();
            }}
          >
            重试
          </button>
        </div>
      )}
      <WarRoomFeedTab
        feedItems={items}
        feedCat={category}
        catalysts={bundle?.catalysts ?? []}
        loading={!items.length && loading}
        failed={!pending && feed.isError}
        keyword={keyword}
        setKeyword={setKeyword}
        day={bundle?.market_gate?.trade_date}
        onChangeFeedCat={setCategory}
        onAskAboutFeedItem={(item) =>
          onAskPrompt(
            "核对 " +
              (item.published_at || item.trade_date) +
              " " +
              item.source_name +
              " 的「" +
              item.title.slice(0, 120) +
              "」，列出相关股票、直接证据和待核实的影响。",
            ""
          )
        }
        onAskAboutCatalyst={(cat) =>
          onAskPrompt(
            "检查 " +
              cat.trade_date +
              " 事件「" +
              cat.title.slice(0, 160) +
              "」与相关股票的直接证据和可能反证。",
            ""
          )
        }
        onAskGeneralPrompt={(prompt) => onAskPrompt(prompt, "")}
        onInspectStock={onInspectStock}
        onSwitch={onSwitchTab}
      />
    </>
  );
}
