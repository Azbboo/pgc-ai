import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { StrategyVersionRecord } from "@/types/terminal";
import { StrategyEvolutionLabSection } from "../StrategyEvolutionLabSection";
import { groupVersionsByStrategy } from "../strategyEvolutionUtils";

beforeEach(() => { vi.stubGlobal("React", React); });
afterEach(() => { vi.unstubAllGlobals(); });

function version(status: StrategyVersionRecord["status"], strategy_id: StrategyVersionRecord["strategy_id"] = "auction_hunter"): StrategyVersionRecord {
  return {
    strategy_id, strategy_name: strategy_id === "first_board" ? "首板" : "竞价猎手",
    version_id: strategy_id + "@" + status, version_tag: status === "RETIRED" ? "v3" : "v1",
    parent_version_id: "", status, params: {}, summary: {}, change_note: "版本记录",
    created_at: "2026-01-01", promoted_at: "2026-01-01",
  };
}

function timeline(version_tree: StrategyVersionRecord[]) {
  return renderToStaticMarkup(
    <StrategyEvolutionLabSection
      evo={{ version_tree, proposals: [], shadow_versions: [], latest_trade_date: "", history_days: 0, overall_brief: "", pending_count: 0 }}
      focusedStrategy="ALL" isAdmin actingId={null} onClearFocus={vi.fn()}
      onProposalAction={vi.fn()} onRollback={vi.fn()} onRetireShadow={vi.fn()}
    />
  );
}

it("keeps retired and archived-only groups in a closed, read-only history section", () => {
  for (const history of [[version("RETIRED"), version("ARCHIVED")], [version("ARCHIVED")]]) {
    const html = timeline([version("ACTIVE", "first_board"), ...history]);
    const details = html.match(/<details[^>]*>[\s\S]*?<\/details>/)?.[0] ?? "";
    expect(details).toContain("已退役历史策略（1 套）");
    expect(details).not.toMatch(/<details[^>]*\bopen/);
    expect(details).toContain("竞价猎手");
    expect(details).not.toContain("首板");
    expect(details).not.toMatch(/回滚启用|转正启用|核对转正条件|当前 v/);
    expect(details).toContain("已归档");
    if (history.length === 2) expect(details).toMatch(/bg-subtle text-ink2[^>]*>已退役</);
    expect(html).toContain("当前 v1");
  }
});

it("sorts RETIRED last without removing rollback for a live group's archived release", () => {
  const versions = [version("RETIRED"), version("SHADOW"), version("ARCHIVED"), version("ACTIVE")];
  expect(groupVersionsByStrategy(versions, "ALL")[0].versions.map(v => v.status))
    .toEqual(["ACTIVE", "SHADOW", "ARCHIVED", "RETIRED"]);
  expect(timeline(versions).match(/回滚启用/g)).toHaveLength(1);
});
