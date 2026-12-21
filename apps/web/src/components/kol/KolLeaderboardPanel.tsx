"use client";

import { UnderlineTabs } from "@/components/shared/UnderlineTabs";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useSheetField } from "@/hooks/useSheetField";
import { kolApi } from "@/lib/kolApi";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { KolAuthorLeaderboard } from "./KolAuthorLeaderboard";
import { KolHotRankingsPanel } from "./KolHotRankingsPanel";
import { KolRecentFeedList } from "./KolRecentFeedList";

const views = [
  ["rankings", "热议方向与个股"],
  ["recent", "最新实盘点评"],
  ["leaderboard", "实盘博主胜率榜"],
] as const;

type SubMode = (typeof views)[number][0];
type Props = {
  onAskStock: (symbol: string, name: string, review: string) => void;
};

export function KolLeaderboardPanel({ onAskStock }: Props) {
  const accessToken = useAuthStore((s) => s.accessToken);
  const owner = useAuthStore((s) => s.accessToken ? s.authUser?.user_id ?? null : null);
  const inspectStock = useTerminalStore((s) => s.openQuickView);
  const openFullWatch = useTerminalStore((s) => s.openFullWatch);
  const [subMode, setSubMode] = useSheetField<SubMode>("intel/kol/view", "rankings");
  const [selectedId, setSelectedId] = useState("");
  const recent = useQuery({
    queryKey: ["intel", "kol", owner, "recent"],
    queryFn: () => kolApi.listRecentReviews(80, false, accessToken),
    enabled: subMode === "recent",
    staleTime: 20_000,
    retry: false,
  });

  function showAuthor(id: string) {
    setSelectedId(id);
    setSubMode("leaderboard");
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col text-xs lg:overflow-hidden">
      <UnderlineTabs<SubMode>
        size="sm"
        ariaLabel="选手热议子视图"
        items={views.map(([key, label]) => ({ key, label }))}
        activeKey={subMode}
        onChange={setSubMode}
      />
      <div className="pgc-section-row flex min-h-0 min-w-0 flex-1 flex-col lg:overflow-hidden">
        {subMode === "rankings" ? (
          <KolHotRankingsPanel onInspectStock={inspectStock} onInspectAuthor={showAuthor} />
        ) : subMode === "recent" ? (
          recent.isError && !recent.data ? <p role="status" className="p-4 text-ink2">实盘点评读取失败，请刷新重试。</p> :
          <KolRecentFeedList
            reviews={recent.data?.reviews ?? []}
            loading={recent.isLoading}
            onInspectStock={inspectStock}
            onSelectStock={openFullWatch}
            onInspectAuthor={showAuthor}
            onAskStock={onAskStock}
          />
        ) : (
          <KolAuthorLeaderboard initialId={selectedId} inspectStock={inspectStock} />
        )}
      </div>
    </div>
  );
}
