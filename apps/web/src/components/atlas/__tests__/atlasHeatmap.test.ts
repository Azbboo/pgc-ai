import { describe, expect, it } from "vitest";
import type { AnatomyPartItem } from "@/types/terminal";
import { computePartHeatStyle, getAtlasLegend } from "../atlasHeatmap";

const SAMPLE_PART: AnatomyPartItem = {
  part_id: "robot_head",
  code: "01",
  name: "头部视觉大脑",
  tier_label: "感知与决策",
  cost_share_pct: 10,
  cost_range_label: "8%~12%",
  hotspot_x: 50,
  hotspot_y: 15,
  callout_side: "left",
  callout_y: 15,
  accent: "optic",
  barrier_tag: "3D视觉",
  description: "测试部位",
  pct_chg: 4.5,
  cum_5d_pct: 18.0,
  cum_20d_pct: 12.0,
  lag_vs_track_5d: 4.2,
  today_accel: 1.5,
  total_amount_yi: 45.0,
  zt_count: 1,
  up_count: 5,
  stock_count: 6,
  universe_count: 7,
  sample_5d: 6,
  sample_20d: 4,
  stage_key: "IGNITING",
  stage_label: "今日刚初动",
  stage_tone: "gold",
  stage_hint: "",
  leader_name: "凌云光",
  leader_pct: 10.0,
  low_pos_count: 4,
  stocks: [],
};

describe("Atlas 4-mode real-time heatmap engine", () => {
  it("maps positive gain to red in red-up mode and green in green-up mode", () => {
    const redUp = computePartHeatStyle(SAMPLE_PART, "today_pct", "red-up", true);
    const greenUp = computePartHeatStyle(SAMPLE_PART, "today_pct", "green-up", true);
    expect(redUp.hex.toLowerCase()).toBe("#f23645");
    expect(greenUp.hex.toLowerCase()).toBe("#089981");
  });

  it("highlights lagging parts and dims already-climaxed parts in laggard_ambush mode", () => {
    const lagging = computePartHeatStyle(SAMPLE_PART, "laggard_ambush", "red-up", true);
    const climaxed = computePartHeatStyle(
      { ...SAMPLE_PART, lag_vs_track_5d: -3.5 },
      "laggard_ambush",
      "red-up",
      true
    );
    expect(lagging.opacityDim).toBe(1);
    expect(lagging.emissiveIntensity).toBeGreaterThan(0.8);
    expect(climaxed.opacityDim).toBeLessThan(0.5);
  });

  it("distinguishes a missing window from an observed flat session", () => {
    const sparse = { ...SAMPLE_PART, pct_chg: 0, cum_5d_pct: null, lag_vs_track_5d: null };
    for (const mode of ["cum_5d", "laggard_ambush"] as const) {
      expect(computePartHeatStyle(sparse, mode, "red-up", true).metricTag).toBe("待核验");
    }
    expect(computePartHeatStyle(sparse, "today_pct", "green-up", false).metricTag).toBe("0.00%");
  });

  it("provides valid continuous legend metadata for all 4 modes", () => {
    for (const mode of ["today_pct", "cum_5d", "laggard_ambush", "structural"] as const) {
      const leg = getAtlasLegend(mode, "red-up");
      expect(leg.title.length).toBeGreaterThan(2);
      expect(leg.gradientCss).toContain("linear-gradient");
    }
  });
});
