import fs from "node:fs";
import path from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";
import { normalizeFollowTargetKey } from "@/hooks/useIntelFollows";
import { followApi } from "../followApi";

const FORBIDDEN_DEV_JARGON = [
  /\bDuckDB\b/i,
  /\bRedis\b/i,
  /\bPostgreSQL\b/i,
  /\bFastAPI\b/i,
  /\bWebSocket\b/i,
  /\bMeoZ\b/i,
  /\bTavily\b/i,
  /\bBocha\b/i,
  /\bOPRA\b/i,
  /\bPolygon\b/i,
  /\bMassive\b/i,
  /\bARB_0[1-5]\b/,
  /\bLayer-1\b/i,
];

const UI_FILES_TO_CHECK = [
  "../../components/shared/FollowToggleButton.tsx",
  "../../components/alerts/FollowsNotificationTab.tsx",
  "../../components/agent/AgentWarRoomWorkspace.tsx",
  "../../components/agent/WarRoomOverviewTab.tsx",
  "../../components/agent/WarRoomConclusionPane.tsx",
  "../../components/agent/WarRoomFeedTab.tsx",
  "../../components/kol/KolHotRankingsPanel.tsx",
  "../../components/kol/KolRecentFeedList.tsx",
  "../../components/kol/KolLeaderboardPanel.tsx",
  "../../components/kol/KolAuthorLeaderboard.tsx",
  "../../components/intel/MarketIntelWorkspace.tsx",
  "../../components/deduction/SeatLeaderboardDetail.tsx",
  "../../components/deduction/SeatLeaderboardPanel.tsx",
];

describe("Intel follows client, key normalization, quick-view wiring & jargon checks", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("normalizes stock target keys cleanly while preserving seat and KOL identifiers", () => {
    expect(normalizeFollowTargetKey("STOCK", "600089")).toBe("600089.SH");
    expect(normalizeFollowTargetKey("STOCK", "300059")).toBe("300059.SZ");
    expect(normalizeFollowTargetKey("STOCK", "835185")).toBe("835185.BJ");
    expect(normalizeFollowTargetKey("STOCK", "600089.sh")).toBe("600089.SH");
    expect(normalizeFollowTargetKey("SEAT", " 陈小群 ")).toBe("陈小群");
    expect(normalizeFollowTargetKey("KOL", "kol-seed-yangjia")).toBe("kol-seed-yangjia");
  });

  it("sends authenticated HTTP requests for follow CRUD, feed & mark-read", async () => {
    const fetchMock = vi.fn().mockImplementation(() =>
      Promise.resolve(
        new Response(
          JSON.stringify({ follows: [], events: [], unread_count: 0, unread_by_follow: {} }),
          {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }
        )
      )
    );
    vi.stubGlobal("fetch", fetchMock);

    await followApi.getFeed("tok-1", { days: 7, limit: 40, target_type: "STOCK" });
    await followApi.createFollow("tok-1", {
      target_type: "SEAT",
      target_key: "陈小群",
      target_name: "陈小群",
    });
    await followApi.markRead("tok-1", null);
    await followApi.deleteFollow("tok-1", "f-123");

    expect(fetchMock).toHaveBeenCalledTimes(4);
    expect(String(fetchMock.mock.calls[0]?.[0])).toContain(
      "/intel/follows/feed?days=7&limit=40&target_type=STOCK"
    );
    const reqHeaders = new Headers((fetchMock.mock.calls[0]?.[1] as RequestInit)?.headers);
    expect(reqHeaders.get("Authorization")).toBe("Bearer tok-1");
    expect(String(fetchMock.mock.calls[1]?.[0])).toContain("/intel/follows");
    expect((fetchMock.mock.calls[1]?.[1] as RequestInit)?.method).toBe("POST");
    expect(String(fetchMock.mock.calls[2]?.[0])).toContain("/intel/follows/mark-read");
    expect(String(fetchMock.mock.calls[3]?.[0])).toContain("/intel/follows/f-123");
    expect((fetchMock.mock.calls[3]?.[1] as RequestInit)?.method).toBe("DELETE");
  });

  it("keeps all follow & intel UI files free of dev/vendor jargon and wires quick-view inspection", () => {
    for (const rel of UI_FILES_TO_CHECK) {
      const fullPath = path.resolve(__dirname, rel);
      const src = fs.readFileSync(fullPath, "utf-8");
      for (const pat of FORBIDDEN_DEV_JARGON) {
        expect(pat.test(src), `Forbidden term ${pat} found in ${rel}`).toBe(false);
      }
    }

    const feedSrc = fs.readFileSync(
      path.resolve(__dirname, "../../components/agent/WarRoomFeedTab.tsx"),
      "utf-8"
    );
    expect(feedSrc).toContain("onInspectStock");

    const kolSrc = fs.readFileSync(
      path.resolve(__dirname, "../../components/kol/KolLeaderboardPanel.tsx"),
      "utf-8"
    );
    expect(kolSrc).toContain("openQuickView");
    const authors = fs.readFileSync(path.resolve(__dirname, "../../components/kol/KolAuthorLeaderboard.tsx"), "utf-8");
    expect(authors).toContain("FollowToggleButton");

    const seatSrc = fs.readFileSync(
      path.resolve(__dirname, "../../components/deduction/SeatLeaderboardPanel.tsx"),
      "utf-8"
    );
    expect(seatSrc).toContain("openQuickView");
    expect(seatSrc).toContain("FollowToggleButton");
  });
});
