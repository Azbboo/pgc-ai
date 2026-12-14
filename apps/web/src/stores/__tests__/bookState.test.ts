import { describe, expect, it } from "vitest";
import { mergeBook, reviewEdits } from "../bookState";
import type { RiskBookResponse } from "@/types/core";

const blank = { bookBase: null, sopRegime: "", sopTheme: "", sopPicks: [] as string[] };
const initial: RiskBookResponse = {
  user_id: "alpha",
  revision: 1,
  updated_at: "2026-11-01 11:12:23",
  sop_regime: "盘前",
  sop_theme: "制造",
  sop_picks: ["600410.SH"],
  slots: [],
  trade_logs: [],
};
const ready = { ...blank, ...mergeBook(blank, initial) };

describe("member plan sync", () => {
  it("does not replace new records with a late response or a different member", () => {
    expect(mergeBook(ready, { ...initial, revision: 0, updated_at: "2026-11-01 19:12:23" })).toEqual({});
    expect(mergeBook(ready, { ...initial, user_id: "beta" })).toEqual({});
  });

  it("accepts a newer revision even if the previous database clock was eight hours ahead", () => {
    const next = mergeBook(ready, {
      ...initial,
      revision: 2,
      updated_at: "2026-11-01 03:12:24",
      sop_picks: ["600519.SH"],
    });
    expect(next.bookBase?.revision).toEqual(2);
    expect(next.sopPicks).toEqual(["600519.SH"]);
  });

  it("preserves an unsaved note when another window adds a symbol and checks the original before saving", () => {
    const editing = { ...ready, sopTheme: "本地草稿", sopPicks: ["600410.SH", "688256.SH"] };
    const response = {
      ...initial,
      sop_picks: ["600519.SH"],
      sop_theme: "其他页面已改",
      updated_at: "2026-11-02 09:15:00",
    };
    const next = { ...editing, ...mergeBook(editing, response) };
    expect(next.sopTheme).toBe("本地草稿");
    expect(next.sopPicks).toEqual(["600519.SH", "688256.SH"]);
    expect(reviewEdits(next)).toMatchObject({
      previous_theme: "制造",
      theme: "本地草稿",
      add: ["688256.SH"],
      remove: [],
    });
  });

  it("accepts the server copy when saving the current draft", () => {
    const editing = { ...ready, sopRegime: "回看" };
    const state = { ...editing, ...mergeBook(editing, { ...initial, sop_regime: "回看" }) };
    expect(reviewEdits(state).previous_regime).toBe("回看");
    expect(() => reviewEdits(blank)).toThrow();
  });
});
