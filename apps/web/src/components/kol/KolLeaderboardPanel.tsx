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

function parseKolViewParam(raw: string | null): KolSubMode | null {
  const v = (raw ?? "").trim().toLowerCase();
  if (v === "rankings" || v === "recent" || v === "leaderboard") return v;
  return null;
}

// Capture ?view= at module boot before workspace route legacy cleanup strips "view" on cold load.
let pendingBootKolView: KolSubMode | null =
  typeof window !== "undefined" && window.location.pathname === "/agent"
    ? parseKolViewParam(new URLSearchParams(window.location.search).get("view"))
    : null;

function consumeBootKolView(): KolSubMode | null {
  const v = pendingBootKolView;
  pendingBootKolView = null;
  return v;
}

type Props = {
  onAskStock: (symbol: string, name: string, review: string) => void;
};

export function KolLeaderboardPanel({ onAskStock }: Props) {
  const searchParams = useSearchParams();
  const urlView = parseKolViewParam(searchParams?.get("view") ?? searchParams?.get("sub") ?? null);
  const urlAuthor = (searchParams?.get("author") ?? "").trim();
  const urlSymbol = (searchParams?.get("symbol") ?? "").trim();

  const accessToken = useAuthStore((s) => s.accessToken);
  const owner = useAuthStore((s) => (s.accessToken ? s.authUser?.user_id ?? null : null));
  const inspectStock = useTerminalStore((s) => s.openQuickView);
  const openFullWatch = useTerminalStore((s) => s.openFullWatch);
  const [savedMode, setSavedMode] = useSheetField<KolSubMode>("intel/kol/view", "rankings");
  const [pinnedMode, setPinnedMode] = useState<KolSubMode | null>(
    () => urlView ?? consumeBootKolView() ?? (urlAuthor ? "leaderboard" : null)
  );
  const [selectedAuthor, setSelectedAuthor] = useState(urlAuthor);

  const subMode: KolSubMode = urlView ?? (urlAuthor ? "leaderboard" : pinnedMode ?? savedMode);

  useEffect(() => {
    if (urlView) {
      setPinnedMode(urlView);
      setSavedMode(urlView);
    } else if (urlAuthor) {
      setPinnedMode("leaderboard");
      setSavedMode("leaderboard");
    }
  }, [urlView, urlAuthor, setSavedMode]);

  useEffect(() => {
    if (urlAuthor) setSelectedAuthor(urlAuthor);
  }, [urlAuthor]);

  function changeSubMode(next: KolSubMode) {
    setPinnedMode(next);
    setSavedMode(next);
    setFilters({
      view: next === "rankings" ? null : next,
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
    setPinnedMode("leaderboard");
    setSavedMode("leaderboard");
    setFilters({ view: "leaderboard", author: id || null });
  }

  const kolNav = { subMode, onChangeSub: changeSubMode };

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
        recent.isError && !recent.data ? (
          <p role="status" className="p-4 text-ink2">
            实盘点评读取失败，请刷新重试。
          </p>
        ) : (
          <KolRecentFeedList
            {...kolNav}
            reviews={recent.data?.reviews ?? []}
            loading={recent.isLoading}
            onInspectStock={inspectStock}
            onSelectStock={openFullWatch}
            onInspectAuthor={showAuthor}
            onAskStock={onAskStock}
          />
        )
      ) : (
        <KolAuthorLeaderboard
          {...kolNav}
          initialId={selectedAuthor || urlAuthor}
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
