import fs from "node:fs";
import path from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  catalystStrengthMeta,
  formatBriefSlotLabel,
  formatFeedTime,
  resolveIntelHubTab,
} from "@/components/agent/warRoomFormat";
import { buildScreenerQuadrantLayout } from "@/components/screener/screenerQuadrantLayout";
import { useAuthStore } from "@/stores/useAuthStore";
import type { StrategyArenaPickItem, StrategyQuadrantSpec } from "@/types/terminal";
import { pathToView, viewToPath, VIEW_LABELS } from "../routes";
import { consumeSsePost, type SseEventPacket } from "../tradingAgentApi";

const AGENT_COMPONENTS_DIR = path.resolve(__dirname, "../../components/agent");
const KOL_PANEL_PATH = path.resolve(__dirname, "../../components/kol/KolLeaderboardPanel.tsx");
const SCREENER_SVG_PATH = path.resolve(__dirname, "../../components/screener/ScreenerQuadrantSvg.tsx");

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

function makeStreamResponse(chunks: string[], status = 200): Response {
  const encoder = new TextEncoder();
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const c of chunks) {
        controller.enqueue(encoder.encode(c));
      }
      controller.close();
    },
  });
  return new Response(stream, {
    status,
    headers: { "Content-Type": "text/event-stream" },
  });
}

describe("Unified Trading & Intel Agent frontend routing, SSE & quadrant redesign", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    useAuthStore.getState().clearAuth();
  });

  it("maps /agent and /intel to separate workspaces", () => {
    expect(pathToView("/agent")).toBe("agent");
    expect(pathToView("/intel")).toBe("intel");
    expect(viewToPath("intel")).toBe("/intel");
    expect(VIEW_LABELS.intel).toBe("市场情报");
    expect(viewToPath("agent")).toBe("/agent");
    expect(VIEW_LABELS.agent).toBe("AI 精选");
  });

  it("keeps user-facing A-share War Room & KOL UI free of vendor/dev jargon", () => {
    const files = fs
      .readdirSync(AGENT_COMPONENTS_DIR)
      .filter((f) => f.endsWith(".tsx"));
    expect(files.length).toBeGreaterThanOrEqual(4);
    for (const file of files) {
      const content = fs.readFileSync(path.join(AGENT_COMPONENTS_DIR, file), "utf-8");
      for (const pat of FORBIDDEN_DEV_JARGON) {
        expect(pat.test(content), `Forbidden dev/vendor term ${pat} found in ${file}`).toBe(false);
      }
    }
    const kolContent = fs.readFileSync(KOL_PANEL_PATH, "utf-8");
    for (const pat of FORBIDDEN_DEV_JARGON) {
      expect(pat.test(kolContent), `Forbidden dev/vendor term ${pat} found in KolLeaderboardPanel.tsx`).toBe(false);
    }
  });

  it("resolves intel hub tabs, brief slot labels, feed timestamps and catalyst strength cleanly", () => {
    expect(resolveIntelHubTab("kol")).toBe("kol");
    expect(resolveIntelHubTab("FEED")).toBe("feed");
    expect(resolveIntelHubTab("intel")).toBe("feed");
    expect(resolveIntelHubTab("")).toBe("feed");
    expect(resolveIntelHubTab(null)).toBe("feed");

    expect(formatBriefSlotLabel("PREMARKET_0845")).toBe("08:45 盘前定调");
    expect(formatBriefSlotLabel("POSTMARKET_1730")).toBe("17:30 盘后剧本");
    expect(formatBriefSlotLabel("")).toBe("每日简报");

    expect(formatFeedTime("2026-12-09 09:32:10")).toBe("09:32");
    expect(formatFeedTime("2026-12-09")).toBe("12-09");
    expect(formatFeedTime("invalid-time", "2026-12-08")).toBe("12-08");
    expect(formatFeedTime("", "")).toBe("--:--");

    expect(catalystStrengthMeta("HIGH").label).toBe("强催化");
    expect(catalystStrengthMeta("MEDIUM").label).toBe("重点关注");
    expect(catalystStrengthMeta("LOW").label).toBe("常规跟踪");
  });

  it("refreshes expired access token on SSE 401 and streams chunked events cleanly", async () => {
    useAuthStore.getState().setAuth(
      {
        user_id: "u-sse-1",
        username: "trader1",
        display_name: "交易员",
        role: "trader",
        plan_code: "pro",
      },
      "expired-token"
    );

    const fetchMock = vi
      .fn()
      // 1. First SSE POST returns 401
      .mockResolvedValueOnce(new Response(JSON.stringify({ detail: "expired" }), { status: 401 }))
      // 2. Silent refresh succeeds
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            access_token: "fresh-sse-token",
            user: {
              user_id: "u-sse-1",
              username: "trader1",
              display_name: "交易员",
              role: "trader",
            },
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        )
      )
      // 3. Retried SSE POST streams progressive multi-chunk frames with CRLF and tail block
      .mockResolvedValueOnce(
        makeStreamResponse([
          'event: status\r\ndata: {"phase":"init","label":"正在核验"}\r\n\r\n',
          'event: delta\ndata: {"text":"第一段"}',
          '\n\nevent: done\ndata: {"reply":"第一段"}',
        ])
      );
    vi.stubGlobal("fetch", fetchMock);

    const events: SseEventPacket[] = [];
    await consumeSsePost("/trading-agent/chat/stream", { message: "测试" }, "expired-token", (pkt) => {
      events.push(pkt);
    });

    expect(useAuthStore.getState().accessToken).toBe("fresh-sse-token");
    expect(events.map((e) => e.event)).toEqual(["status", "delta", "done"]);
    expect(events[1].data.text).toBe("第一段");
    expect(fetchMock).toHaveBeenCalledTimes(3);
  });

  it("renders flat optical reticle quadrant scatter (no 3D orb spheres or bloated radii)", () => {
    const svgSource = fs.readFileSync(SCREENER_SVG_PATH, "utf-8");
    expect(svgSource).not.toContain("radialGradient");
    expect(svgSource).not.toContain("orb-S");
    expect(svgSource).not.toContain("feGaussianBlur");

    const quadrant: StrategyQuadrantSpec = {
      x_label: "5日量比（倍）",
      y_label: "当日涨幅（%）",
      sweet_x: [1.5, 3.0],
      sweet_y: [2.5, 9.5],
      sweet_label: "健康放量启动甜区",
    };
    const items: StrategyArenaPickItem[] = [
      {
        symbol: "300502.SZ",
        code: "300502",
        name: "新易盛",
        industry: "光模块",
        price: 112.5,
        pct_chg: 6.8,
        amount_yi: 45.2,
        score: 92,
        grade: "S",
        rank_idx: 1,
        emotion_stage: "ferment",
        emotion_temp: 68,
        sector_zt_count: 5,
        signal_tag: "放量启动",
        reason_brief: "主线核心放量",
        quadrant: { x: 2.2, y: 6.8, size: 45.2, sweet: true },
        factors: {},
        levels: {
          strike_low: 108,
          strike_high: 111,
          stop_price: 102,
          target_price: 128,
          rr_ratio: 2.4,
          ma5: 109,
          ma10: 104,
        },
      },
      {
        symbol: "002261.SZ",
        code: "002261",
        name: "拓维信息",
        industry: "算力",
        price: 28.4,
        pct_chg: 3.2,
        amount_yi: 32.0,
        score: 80,
        grade: "A",
        rank_idx: 2,
        emotion_stage: "ferment",
        emotion_temp: 68,
        sector_zt_count: 4,
        signal_tag: "均线承接",
        reason_brief: "回踩5日线",
        quadrant: { x: 1.8, y: 3.2, size: 32.0, sweet: true },
        factors: {},
        levels: {
          strike_low: 27.5,
          strike_high: 28.2,
          stop_price: 26.0,
          target_price: 32.5,
          rr_ratio: 2.1,
          ma5: 27.8,
          ma10: 26.5,
        },
      },
    ];

    const layout = buildScreenerQuadrantLayout({
      visibleItems: items,
      allItems: items,
      quadrant,
      tall: false,
      isLarge: false,
    });
    expect(layout.nodes).toHaveLength(2);
    for (const node of layout.nodes) {
      expect(node.r).toBeLessThanOrEqual(6.5);
      expect(node.r).toBeGreaterThanOrEqual(3.5);
    }
    expect(layout.zoneLabels.topRight).toBe("放量主升共振");
    expect(layout.nodes[0].labelBox?.nameText).toBe("新易盛");
  });
});
