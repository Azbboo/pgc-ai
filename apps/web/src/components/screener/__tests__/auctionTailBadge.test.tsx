import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { AuctionCandidateItem, AuctionStockHistoryPayload } from "@/types/callAuction";
import { AuctionCandidateCards } from "../AuctionCandidateCards";
import { AuctionPhoneList } from "../AuctionPhoneList";
import { AuctionWindVaneStrip } from "../AuctionWindVaneStrip";
import { AuctionStockDetailPanel } from "../AuctionStockDetailPanel";
import {
  formatTailDetailLine,
  secondaryRiskReason,
  sortAuctionCandidates,
  tailPatternBadge,
} from "../auctionTableHelpers";

const day = "2026-12-11";
const base: AuctionCandidateItem = {
  name: "样本甲", code: "600410", symbol: "600410.SH", strategy_tags: ["auction_hunter"],
  strategy_labels: ["竞价猎手抢筹"], hunter_score: 82, hunter_grade: "A", sector_name: "机器人",
  sector_score: 16, peer_rank: 2, seal_state: "none", chg_risk_flag: false, gate_passed: true,
  veto_reasons: [], dual_ai_prob: 82, dual_ai_raw: 80, pro_score: 78, k3_risk: 6,
  dual_veto: false, verdict_tier: "A_PICK", engine_mode: "", m_price: 10.32, auc_pct_chg: 3.2,
  auc_amt_yi: 1.24, auc_vol_ratio: 2.1, auc_to_pre_vol_pct: 3.2, auc_net_wan: 540,
  cur_price: 10.51, cur_pct_chg: 5.1, after_auc_pct: 1.84, brief: { prev_boards: 1 },
};
const dump: AuctionCandidateItem = {
  ...base, tail_pattern: "SEVERE_DUMP", dual_ai_prob: 98, verdict_tier: "HIGH_RISK",
  pct_0920: 5, pct_0924: 10, pct_0925: 3.2, open_bid_pct: -1.8,
  tail_summary: "09:20 +5.0% → 09:24 +10.0% → 09:25 +3.2%",
  tail_60s_chg: -6.8, drop_from_0920_peak: -6.8, late_smash_zt: true, tail_hard_block: true,
  veto_reasons: ["尾段砸盘警示", "风险提示：09:24涨停尾段砸开", "逼近10日异动红线"],
};
const fade: AuctionCandidateItem = {
  ...base, name: "样本乙", code: "600411", symbol: "600411.SH", tail_pattern: "MILD_FADE",
  tail_summary: "09:20 +4.6% → 09:24 +4.3% → 09:25 +3.2%",
  tail_60s_chg: -1.1, drop_from_0920_peak: -1.4, open_bid_pct: 0,
};
const surge: AuctionCandidateItem = {
  ...base, name: "样本丙", code: "600412", symbol: "600412.SH", tail_pattern: "TAIL_SURGE",
  tail_summary: "09:20 +1.3% → 09:24 +1.4% → 09:25 +3.2%",
  tail_60s_chg: 1.8, drop_from_0920_peak: 0, open_bid_pct: 1.9, dual_ai_prob: 95,
};
const steady: AuctionCandidateItem = {
  ...base, name: "样本丁", code: "600413", symbol: "600413.SH", tail_pattern: "STEADY",
  tail_summary: "09:20 +3.2% → 09:24 +3.2% → 09:25 +3.2%", tail_60s_chg: 0,
};
const ambush: AuctionCandidateItem = {
  ...base, name: "样本己", code: "600415", symbol: "600415.SH", tail_pattern: "TAIL_AMBUSH",
  tail_summary: "09:20 +1.2% → 09:24 +1.5% → 09:25 +3.8%", tail_60s_chg: 2.3, drop_from_0920_peak: 0,
  tail_hard_block: false,
};
const dataMissing: AuctionCandidateItem = {
  ...base, name: "样本庚", code: "600416", symbol: "600416.SH", tail_pattern: "DATA_MISSING",
  tail_summary: "", tail_60s_chg: null, drop_from_0920_peak: null,
};
const missing = { ...base, name: "样本戊", code: "600414", symbol: "600414.SH" };
const rows = [dump, fade, surge, steady, missing];
const dumpTitle = dump.tail_summary + " · 尾60秒 -6.80% · 较09:20高点回落 -6.80% · 09:24涨停尾段砸开 · 已拦截核心抢筹与S级";

beforeEach(() => { vi.stubGlobal("React", React); });
afterEach(() => { vi.unstubAllGlobals(); });

describe("竞价尾段标签和排序", () => {
  it.each([
    [dump, "尾段砸盘警示", "dump", "border-gold/55 bg-gold/15 text-gold font-medium", "bg-gold", dumpTitle],
    [fade, "尾段回落", "fade", "border-gold/40 bg-gold/10 text-gold", "bg-gold",
      fade.tail_summary + " · 尾60秒 -1.10% · 较09:20高点回落 -1.40%"],
    [surge, "尾段抢筹", "surge", "border-up/40 bg-up/10 text-up", "bg-up",
      surge.tail_summary + " · 尾60秒 +1.80%"],
    [ambush, "尾段暴拉警示", "ambush", "border-gold/55 bg-gold/15 text-gold font-medium", "bg-gold",
      ambush.tail_summary + " · 尾60秒 +2.30%"],
    [dataMissing, "尾段缺测", "missing", "border-hairline bg-subtle text-ink2", "bg-ink2",
      "暂无可比尾段逐笔轨迹"],
  ] as const)("只显示有方向的 $0.name 标签", (item, label, tone, chipCls, dotCls, title) => {
    expect(tailPatternBadge(item)).toEqual({ label, tone, chipCls, dotCls, title });
  });

  it("TAIL_AMBUSH 永不标为抢筹或已拦截，桌面与手机口径完全一致", () => {
    const poisoned = { ...ambush, tail_hard_block: true, late_smash_zt: true };
    const badge = tailPatternBadge(poisoned);
    expect(badge?.label).toBe("尾段暴拉警示");
    expect(badge?.chipCls).toContain("text-gold");
    expect(badge?.title).not.toMatch(/抢筹|已拦截/);
    const v6Rows = [ambush, dataMissing, { ...base, symbol: "600417.SH", code: "600417", name: "未知态", tail_pattern: "UNKNOWN_ENUM" }];
    for (const html of [desktop(v6Rows), phone(null, v6Rows)]) {
      expectClean(html);
      expect(html).toContain("尾段暴拉警示");
      expect(html).toContain("尾段缺测");
      expect(html).not.toContain("UNKNOWN_ENUM");
      expect(html).not.toContain("尾段抢筹");
      expect(html).not.toContain("已拦截");
    }
  });

  it("平稳、空值、未归档和未知模式不生成列表标签", () => {
    for (const row of [steady, missing, { ...base, tail_pattern: "" }, { ...base, tail_pattern: "NEW" }]) {
      expect(tailPatternBadge(row)).toBeNull();
    }
  });

  it("只在综合评估中将拦截项置后，组内遵循升降序且不改原数组", () => {
    const low = { ...dump, dual_ai_prob: 40, auc_pct_chg: 8 };
    const source = [dump, fade, low, surge];
    expect(sortAuctionCandidates(source, "score", false)).toEqual([surge, fade, dump, low]);
    expect(sortAuctionCandidates(source, "score", true)).toEqual([fade, surge, low, dump]);
    expect(sortAuctionCandidates(source, "auc_pct_chg", false)[0]).toBe(low);
    expect(source).toEqual([dump, fade, low, surge]);
  });

  it("只剔除砸盘标签已覆盖的警示，保留独立风险", () => {
    expect(secondaryRiskReason(dump)).toBe("逼近10日异动红线");
    const tailOnly = { ...dump, veto_reasons: dump.veto_reasons.slice(0, 2) };
    expect(secondaryRiskReason(tailOnly)).toBe("");
    expect(secondaryRiskReason({ ...tailOnly, chg_risk_flag: true })).toBe("高开防追风险");
    expect(secondaryRiskReason({ ...fade, veto_reasons: ["尾段承接弱"] })).toBe("尾段承接弱");
    expect(secondaryRiskReason({ ...dump, veto_reasons: ["SEVERE_DUMP", "ETF资金流出"] })).toBe("ETF资金流出");
  });

  it("未归档时不推测轨迹，完整数据只格式化有效数值", () => {
    expect(formatTailDetailLine(missing)).toBeNull();
    expect(formatTailDetailLine({ ...missing, tail_60s_chg: 1 })).toBeNull();
    expect(formatTailDetailLine(surge)).toEqual({
      summary: surge.tail_summary, last60: "+1.80%", drop: "", openBid: "+1.90%",
    });
    expect(formatTailDetailLine({ ...fade, tail_summary: "  ", open_bid_pct: null })).toBeNull();
  });
});

function desktop(items = rows) {
  return renderToStaticMarkup(
    <AuctionCandidateCards candidates={items} tradeDate={day} strategyFilter="all" strategyCounts={{ all: rows.length }}
      onChangeStrategyFilter={vi.fn()} selectedSectorName={null} onClearSector={vi.fn()} plans={null} pool={null}
      isHistoricalReplay={false} preview={false} onSelectStock={vi.fn()} onAddToPool={vi.fn()} />
  );
}

function phone(expanded: string | null = null, items = rows) {
  return renderToStaticMarkup(
    <AuctionPhoneList items={items} tradeDate={day} sortKey="score" ascending={false} sort={vi.fn()} plans={null}
      pool={null} historical={false} preview={false} expanded={expanded} toggle={vi.fn()} loading={false}
      history={null} trace={null} inspect={vi.fn()} add={vi.fn()} />
  );
}

function detail(item: AuctionCandidateItem, history: AuctionStockHistoryPayload | null = null) {
  return renderToStaticMarkup(
    <AuctionStockDetailPanel item={item} history={history} trace={null} loading={false} historical />
  );
}

function expectClean(html: string) {
  // Inspect visible text and tooltips, excluding only the intended machine-readable attribute.
  expect(html.replace(/data-tail-pattern="[^"]*"/g, "")).not.toMatch(
    /SEVERE_DUMP|MILD_FADE|TAIL_SURGE|TAIL_AMBUSH|DATA_MISSING|STEADY|shadow_ambush_adj|DuckDB|Redis|MeoZ|\bAPI\b|JSON|NaN|undefined|Infinity|\[object Object\]/i
  );
}

describe("竞价候选列表与分时轨迹", () => {
  it.each([undefined, "   "])("旧记录股票名为 %s 时，列表、风向标与读屏文案用代码", (name) => {
    const candidate = { ...base, name } as AuctionCandidateItem;
    const card = desktop([candidate]);
    const mobile = phone(candidate.symbol, [candidate]);
    const warning = { ...candidate, code: "", symbol: "600411.SH" };
    const strip = renderToStaticMarkup(
      <AuctionWindVaneStrip bellwethers={[candidate]} nuclearWarnings={[warning]}
        overheatWarnings={[{ ...warning, symbol: "600412.SH" }]} onSelectStock={vi.fn()} />
    );
    for (const html of [card, mobile, strip]) expectClean(html);
    expect(card).toContain('aria-label="展开600410竞价轨迹"');
    expect(mobile).toContain('aria-label="收起600410竞价轨迹"');
    for (const html of [card, mobile]) {
      expect(html).toContain('data-stock-name="600410"');
      expect(html).toMatch(/>600410<\/(button|b)>/);
    }
    for (const code of ["600410", "600411.SH", "600412.SH"]) expect(strip).toContain(">" + code + "<");
  });

  it.each([["桌面", desktop], ["手机", (items: AuctionCandidateItem[]) => phone(base.symbol, items)]] as const)(
    "%s 收到损坏的策略标签仍可查看候选与操作入口", (_, render) => {
      for (const bad of ["错误", null, [null, { label: "错误" }]]) {
        const html = render([{ ...base, strategy_labels: bad as unknown as string[] }]);
        expectClean(html);
        expect(html).toContain(base.name);
        expect(html).toContain("竞价稳健主池");
        expect(html).not.toContain("猎手");
        expect(html).not.toContain("错误");
      }
    },
  );

  it.each([["桌面", desktop], ["手机", phone]] as const)("%s一行只标一次，提示包含完整轨迹", (_, render) => {
    const html = render();
    expectClean(html);
    expect(html.match(/data-tail-pattern=/g)).toHaveLength(3);
    for (const row of [dump, fade, surge]) {
      const badge = tailPatternBadge(row)!;
      expect(html).toContain(`data-tail-pattern="${row.tail_pattern}"`);
      expect(html).toContain(`title="${badge.title}"`);
      expect(html.split(badge.label)).toHaveLength(2);
      expect(html).toContain(`h-1.5 w-1.5 rounded-full ${badge.dotCls}`);
    }
    expect(html).not.toMatch(/尾段平稳|风险提示/);
  });

  it("桌面保留八列和操作入口，手机展开保留其他警示", () => {
    const html = desktop();
    expect(html.match(/<th /g)).toHaveLength(8);
    expect(html.match(/aria-label="战术推演"/g)).toHaveLength(rows.length);
    expect(html.match(/bg-optic px-2 py-1 [^>]+>.*?待买预案<\/button>/g)).toHaveLength(rows.length);
    expect(html).toContain("逼近10日异动红线");
    const expanded = phone(dump.symbol);
    expect(expanded).toContain("逼近10日异动红线");
    expect(expanded).not.toContain("风险提示");
    expect(expanded).toContain("已拦截核心抢筹与S级");
    expectClean(expanded);
  });

  it.each([
    [dump, "尾段砸盘警示", "-6.80%"], [fade, "尾段回落", "-1.10%"],
    [surge, "尾段抢筹", "+1.80%"], [steady, "尾段平稳", "0.00%"],
  ] as const)("缺逐笔数据仍显示归档的 $0.name 尾段特征", (item, label, last60) => {
    const html = detail(item);
    expectClean(html);
    expect(html).toMatch(/暂无该日.*竞价尾段特征.*font-mono-num tabular-nums/);
    expect(html).toContain(label);
    expect(html).toContain(item.tail_summary);
    expect(html).toContain("尾60秒 " + last60);
    expect(html.includes("高点回落 ")).toBe(item === dump || item === fade);
    expect(html.includes("尾盘变动 ")).toBe(item === dump || item === surge);
    expect(html.includes("已拦截核心抢筹与S级")).toBe(item === dump);
  });

  it("未归档不贴平稳标签，单独的尾分钟或尾盘变动也能展示", () => {
    expect(detail(missing)).not.toMatch(/尾段特征|尾段平稳/);
    expect(detail({ ...missing, open_bid_pct: 0 })).not.toContain("尾段特征");
    expect(detail({ ...missing, tail_60s_chg: 0 })).toContain("尾60秒 0.00%");
    const bid = detail({ ...missing, open_bid_pct: -0.45 });
    expect(bid).toContain("尾盘变动 -0.45%");
    expect(bid).not.toMatch(/尾段平稳|尾60秒/);
  });

  it("无效数值与内部代码不进入明细或提示，拦截说明位于封单之前", () => {
    const broken = {
      ...dump, tail_summary: "09:20 NaN → undefined", tail_warning: "Redis API", tail_label: "SEVERE_DUMP",
      tail_60s_chg: Number.NaN, open_bid_pct: Number.POSITIVE_INFINITY, drop_from_0920_peak: Number.NEGATIVE_INFINITY,
    };
    expect(tailPatternBadge(broken)?.title).toBe("09:24涨停尾段砸开 · 已拦截核心抢筹与S级");
    expect(detail(broken)).not.toContain("竞价尾段特征");
    const html = detail({ ...broken, tail_summary: dump.tail_summary }, {
      name: dump.name, symbol: dump.symbol, trade_date: day, ticks: [], daily_series: [],
      pattern_tag: "STEADY", pattern_tone: "neutral", seal_timeline: [{ time: "09:24", seal_wan: 120 }],
    });
    expectClean(html);
    expect(html).toMatch(/尾段特征.*已拦截核心抢筹与S级<\/span>.*封单演变/);
    expect(html).not.toMatch(/尾60秒|高点回落|尾盘变动/);
  });
});
