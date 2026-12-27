"use client";

import { useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { setFilters } from "@/components/theme/discoveryRoute";
import { useSheetField } from "@/hooks/useSheetField";
import { kolApi } from "@/lib/kolApi";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { KolAuthorLeaderboard } from "./KolAuthorLeaderboard";
import { KolHotRankingsPanel } from "./KolHotRankingsPanel";
import { KolRecentFeedList } from "./KolRecentFeedList";
import { type KolSubMode } from "./KolWorkbar";

export function parseKolViewParam(raw: string | null): KolSubMode | null {
  const v = (raw ?? "").trim().toLowerCase();
  if (v === "rankings" || v === "recent" || v === "leaderboard") return v;
  return null;
}

type Props = {
  onAskStock: (symbol: string, name: string, review: string) => void;
};

export function KolLeaderboardPanel({ onAskStock }: Props) {
  const searchParams = useSearchParams();
  const urlView = parseKolViewParam(searchParams?.get("sub") ?? searchParams?.get("view") ?? null);
  const urlAuthor = (searchParams?.get("author") ?? "").trim();
  const urlSymbol = (searchParams?.get("symbol") ?? "").trim();

  const accessToken = useAuthStore((s) => s.accessToken);
  const owner = useAuthStore((s) => (s.accessToken ? s.authUser?.user_id ?? null : null));
  const inspectStock = useTerminalStore((s) => s.openQuickView);
  const openFullWatch = useTerminalStore((s) => s.openFullWatch);
  const [savedMode, setSavedMode] = useSheetField<KolSubMode>("intel/kol/view", "rankings");
  const [selectedAuthor, setSelectedAuthor] = useState(urlAuthor);

  // Sync local author strictly with URL: leaving and re-entering without ?author= never restores stale author.
  useEffect(() => {
    setSelectedAuthor(urlAuthor);
  }, [urlAuthor]);

  useEffect(() => {
    if (urlView) {
      setSavedMode(urlView);
    } else if (urlAuthor) {
      setSavedMode("leaderboard");
    }
  }, [urlView, urlAuthor, setSavedMode]);

  const subMode: KolSubMode = urlView ?? (urlAuthor ? "leaderboard" : savedMode);

  function changeSubMode(next: KolSubMode) {
    setSavedMode(next);
    if (next !== "leaderboard") setSelectedAuthor("");
    setFilters({
      sub: next === "rankings" ? null : next,
      view: null,
      ...(next !== "leaderboard" ? { author: null } : {}),
    });
  }

  const recent = useQuery({
    queryKey: ["intel", "kol", owner, "recent"],
    queryFn: () => kolApi.listRecentReviews(80, false, accessToken),
    enabled: subMode === "recent",
    staleTime: 20_000,
    retry: false,
  });

  function showAuthor(id: string) {
    setSelectedAuthor(id);
    setSavedMode("leaderboard");
    setFilters({ sub: "leaderboard", view: null, author: id || null });
  }

  const kolNav = { subMode, onChangeSub: changeSubMode };
  const activeAuthorParam = urlAuthor || selectedAuthor;

  return (
    <div className="flex min-h-0 flex-1 flex-col text-xs lg:overflow-hidden">
      {subMode === "rankings" ? (
        <KolHotRankingsPanel
          {...kolNav}
          onInspectStock={inspectStock}
          onInspectAuthor={showAuthor}
          onAskStock={onAskStock}
        />
      ) : subMode === "recent" ? (
        <KolRecentFeedList
          {...kolNav}
          reviews={recent.data?.reviews ?? []}
          loading={recent.isLoading}
          error={recent.isError && !recent.data}
          onRetry={() => void recent.refetch()}
          onInspectStock={inspectStock}
          onSelectStock={openFullWatch}
          onInspectAuthor={showAuthor}
          onAskStock={onAskStock}
        />
      ) : (
        <KolAuthorLeaderboard
          {...kolNav}
          initialId={activeAuthorParam}
          contextSymbol={urlSymbol}
          inspectStock={inspectStock}
          onAskStock={onAskStock}
          onClearAuthorParam={() => {
            setSelectedAuthor("");
            if (urlAuthor) setFilters({ author: null });
          }}
        />
      )}
    </div>
  );
}
