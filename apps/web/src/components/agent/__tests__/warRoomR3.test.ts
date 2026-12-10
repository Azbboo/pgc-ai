import fs from "node:fs";
import path from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";
import { tradingAgentApi } from "@/lib/tradingAgentApi";
import {
  formatActionVerdictLabel,
  formatMemoryLessonTypeLabel,
  formatMemoryScopeLabel,
  formatProposalTypeLabel,
} from "../warRoomFormat";

const WEB_SRC = path.resolve(__dirname, "../../..");

function readSrc(relPath: string): string {
  return fs.readFileSync(path.join(WEB_SRC, relPath), "utf-8");
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("R3 WarRoomDrawerModal modify-accept, memory controls & pure-Chinese verdict labels", () => {
  it("translates all decision ledger verdicts, proposal types & memory labels to pure Chinese", () => {
    expect(formatActionVerdictLabel("BUY_PLAN")).toBe("低吸计划");
    expect(formatActionVerdictLabel("AUCTION_CONFIRM")).toBe("竞价确认出手");
    expect(formatActionVerdictLabel("AUCTION_ABORT")).toBe("竞价放弃回避");
    expect(formatActionVerdictLabel("HARD_VETO")).toBe("风控硬否决");
    expect(formatActionVerdictLabel("TAKE_PROFIT")).toBe("止盈兑现");

    expect(formatProposalTypeLabel("BATTLE_PLAN_UPSERT")).toBe("明日作战计划");
    expect(formatProposalTypeLabel("MONITOR_RULE_CREATE")).toBe("盘中盯盘预警");
    expect(formatProposalTypeLabel("RISK_BOOK_PLAN")).toBe("风控分仓槽位");
    expect(formatProposalTypeLabel("STRATEGY_EVOLUTION")).toBe("策略影子进化");

    expect(formatMemoryLessonTypeLabel("MISTAKE")).toBe("吃面复盘");
    expect(formatMemoryLessonTypeLabel("VETO_WIN")).toBe("避坑印证");
    expect(formatMemoryLessonTypeLabel("PLAYBOOK_WIN")).toBe("战法印证");
    expect(formatMemoryScopeLabel("PLATFORM")).toBe("平台公共");
    expect(formatMemoryScopeLabel("USER")).toBe("个人沉淀");
  });

  it("wires MODIFY_ACCEPT, memory toggle/weight, pure-Chinese copy & <500-line hygiene in drawer", () => {
    const drawer = readSrc("components/agent/WarRoomDrawerModal.tsx");
    const propCard = readSrc("components/agent/WarRoomProposalCard.tsx");

    expect(drawer.split("\n").length).toBeLessThan(500);
    expect(propCard.split("\n").length).toBeLessThan(500);

    expect(drawer).toContain("formatActionVerdictLabel");
    expect(drawer).toContain("启用中");
    expect(drawer).toContain("已停用");
    expect(drawer).toContain("错题权重");
    expect(drawer).not.toContain("{item.action_verdict}");

    expect(propCard).toContain("MODIFY_ACCEPT");
    expect(propCard).toContain("调参采纳");
    expect(propCard).toContain("修改并采纳");
    expect(propCard).toContain("审批通过后仅写入影子进化提案");

    for (const forbidden of ["AI 评级", "AI 分级", "AI待审", "DuckDB", "Redis", "VWAP"]) {
      expect(drawer).not.toContain(forbidden);
      expect(propCard).not.toContain(forbidden);
    }
  });

  it("calls POST resolve with MODIFY_ACCEPT payload_override and PATCH memory toggle/weight", async () => {
    const mockFetch = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            proposal_id: "prop_1",
            status: "MODIFIED_ACCEPTED",
            payload: { planned_pct: 12 },
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        )
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({ memory_id: "mem_1", is_active: false, weight: 0.5 }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        )
      );
    vi.stubGlobal("fetch", mockFetch);

    const pRes = await tradingAgentApi.resolveProposal(
      "prop_1",
      { decision: "MODIFY_ACCEPT", payload_override: { planned_pct: 12, stop_price: 9.5 } },
      "tok-1"
    );
    expect(pRes.status).toBe("MODIFIED_ACCEPTED");

    const mRes = await tradingAgentApi.updateMemory(
      "mem_1",
      { is_active: false, weight: 0.5 },
      "tok-1"
    );
    expect(mRes).toEqual({ memory_id: "mem_1", is_active: false, weight: 0.5 });

    const [pUrl, pInit] = mockFetch.mock.calls[0] as [string, RequestInit];
    expect(pUrl).toContain("/trading-agent/proposals/prop_1/resolve");
    expect(pInit.method).toBe("POST");
    expect(JSON.parse(String(pInit.body))).toEqual({
      decision: "MODIFY_ACCEPT",
      payload_override: { planned_pct: 12, stop_price: 9.5 },
    });

    const [mUrl, mInit] = mockFetch.mock.calls[1] as [string, RequestInit];
    expect(mUrl).toContain("/trading-agent/memories/mem_1");
    expect(mInit.method).toBe("PATCH");
    expect(JSON.parse(String(mInit.body))).toEqual({ is_active: false, weight: 0.5 });
  });
});
