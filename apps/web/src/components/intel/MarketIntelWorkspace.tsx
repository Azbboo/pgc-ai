"use client";

import { useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { Award, Flame, MessageSquare, RefreshCw } from "lucide-react";
import { keepPreviousData, useIsFetching, useQuery, useQueryClient } from "@tanstack/react-query";
import { useWorkspaceAdvisor } from "@/components/agent/useWorkspaceAdvisor";
import { WarRoomFeedTab } from "@/components/agent/WarRoomFeedTab";
import { resolveIntelHubTab, shortCode, type IntelHubTab } from "@/components/agent/warRoomFormat";
import { KolLeaderboardPanel } from "@/components/kol/KolLeaderboardPanel";
import { FetchingBar } from "@/components/shared/FetchingBar";
import { UnderlineTabs } from "@/components/shared/UnderlineTabs";
import { setFilters } from "@/components/theme/discoveryRoute";
import { useSheetField } from "@/hooks/useSheetField";
import { stockFromLink } from "@/lib/decisionSource";
import { briefingQuery, intelFeedQuery } from "@/lib/workspaceQueries";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";

export function MarketIntelWorkspace() {
  const owner = useAuthStore((s) => s.accessToken ? s.authUser?.user_id : null);
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch);
  return <MarketIntel key={String(hidden) + "/" + (owner || "guest")} />;
}

function MarketIntel() {
  const params = useSearchParams();
  const tab = resolveIntelHubTab(params.get("tab"));
  const switchTab = (next: IntelHubTab) => setFilters({ tab: next });
  const openQuickView = useTerminalStore((s) => s.openQuickView);
  const { advisor, renderAdvisor } = useWorkspaceAdvisor("intel", stockFromLink(params));
  const client = useQueryClient();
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

  const briefing = useQuery({
    ...briefingQuery(null, null),
    enabled: tab === "feed",
    placeholderData: keepPreviousData,
  });
  const feed = useQuery({
    ...intelFeedQuery(category, q.trim()),
    enabled: tab === "feed" && !pending,
    placeholderData: keepPreviousData,
  });
  const bundle = briefing.data;
  const items = feed.data ?? (q.trim() ? [] : (bundle?.feed_preview ?? []).filter(
    (item) => category === "ALL" || item.category === category
  ));
  const fetchingKol = useIsFetching({ queryKey: ["intel", "kol"] });
  const loading = tab === "kol" ? fetchingKol > 0 : pending || feed.isFetching || briefing.isFetching;

  function refresh() {
    if (tab === "kol") {
      void client.invalidateQueries({ queryKey: ["intel", "kol"] });
    } else {
      void feed.refetch();
      void briefing.refetch();
    }
  }

  return (
    <div className="pgc-workspace-frame relative flex min-h-0 w-full min-w-0 flex-col lg:h-full lg:overflow-hidden">
      <FetchingBar active={loading} />
      <UnderlineTabs<IntelHubTab>
        ariaLabel="市场情报主视图"
        items={[
          { key: "feed", label: "催化快讯", icon: <Flame size={14} />, badge: feed.data || bundle ? items.length : null },
          { key: "kol", label: "选手热议", icon: <Award size={14} /> },
        ]}
        activeKey={tab}
        onChange={switchTab}
        className="rounded-t-[var(--desk-round)] border border-hairline bg-panel"
        rightSlot={
          <div className="flex items-center gap-1.5 py-1">
            <button className="desk-button" onClick={() => advisor.setAdvisorOpen(true)}>
              <MessageSquare size={14} /> 问参谋核对
            </button>
            <button className="desk-button" disabled={loading} onClick={refresh}>
              <RefreshCw size={13} className={loading ? "motion-safe:animate-spin" : ""} /> 刷新
            </button>
          </div>
        }
      />
      {tab === "feed" ? (
        <>
          {(feed.isError || briefing.isError) && (
            <div role="status" className="flex justify-between bg-rail px-4 py-1 text-xs text-ink1">
              {feed.isError ? "快讯未能更新，仅展示已读取的消息。" : "相关主线暂时无法更新。"}
              <button className="desk-button" onClick={refresh}>重试</button>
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
            onAskAboutFeedItem={(item) => advisor.openWithPrompt(
              "核对 " + (item.published_at || item.trade_date) + " " + item.source_name + " 的「" +
              item.title.slice(0, 120) + "」，列出相关股票、直接证据和待核实的影响。", ""
            )}
            onAskAboutCatalyst={(cat) => advisor.openWithPrompt(
              "检查 " + cat.trade_date + " 事件「" + cat.title.slice(0, 160) + "」与相关股票的直接证据和可能反证。", ""
            )}
            onAskGeneralPrompt={(prompt) => advisor.openWithPrompt(prompt, "")}
            onInspectStock={openQuickView}
            onSwitch={switchTab}
          />
        </>
      ) : (
        <KolLeaderboardPanel onAskStock={(symbol, name, review) => advisor.openWithPrompt(
          "请结合量价记录核对 " + (name || shortCode(symbol)) + " 的实盘点评，区分事实、观点与反证。\n" +
          review.slice(0, 540), symbol, name
        )} />
      )}
      {renderAdvisor((pick) => openQuickView(pick.symbol))}
    </div>
  );
}
