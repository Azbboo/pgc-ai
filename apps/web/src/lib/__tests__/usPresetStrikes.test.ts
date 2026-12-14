import { describe, expect, it } from "vitest";
import type { ApiUsOptionContractItem as Item } from "@pgc-ai/api-contract";
import { buildPresetLegs, legsToPositionPayload, normalizeLabLeg } from "../usLabHelpers";
import { createBlankLabLeg, patchEditableLabLeg } from "../usLabLegOps";
import { formatOccSymbol } from "../usOptionsHelpers";
import { validateCombination } from "@/components/us/usLedgerEvidence";

const day = "2026-12-18";
function contract(strike: number, kind: "call" | "put" = "call"): Item {
  return {
    underlying: "SPY",
    expiration: day,
    option_type: kind,
    contract_type: kind,
    strike,
    occ_symbol: formatOccSymbol("SPY", day, kind, strike),
    mid: 1.25,
    iv: 0.32,
  };
}

describe("报价、手填假设与稀疏合约链", () => {
  it("缺少标的价、权利金或波动率时禁用记账，不合成行情", () => {
    const preset = buildPresetLegs("SINGLE", "SPY", 0, "");
    expect(preset[0]).toMatchObject({
      strike: 0,
      entry_price: 0,
      iv: 0,
      expiration: "",
      occ_symbol: "",
      assumed: true,
    });
    expect(validateCombination(preset, "SPY", day)).toContain("到期日");
    const draft = createBlankLabLeg("SPY", 600, day);
    expect(draft).toMatchObject({ entry_price: 0, iv: 0, assumed: true });
    expect(validateCombination([draft], "SPY", day)).toContain("入场价");
    expect(() => legsToPositionPayload("SPY", "paper", "手填", [draft])).toThrow(/入场价/);
    const filled = patchEditableLabLeg(draft, { entry_price: 0.24, iv: 0.3 });
    expect(validateCombination([filled], "SPY", day)).toBeNull();
    expect(legsToPositionPayload("SPY", "paper", "手填", [filled]).legs[0].entry_price).toBe(0.24);
  });

  it("不复用价差的两条腿，缺失的外侧合约保留待填", () => {
    const spread = buildPresetLegs("VERTICAL_SPREAD", "SPY", 600, day, [contract(600)]);
    expect(spread[0].entry_price).toBe(1.25);
    expect(spread[1]).toMatchObject({ strike: 620, entry_price: 0, iv: 0, assumed: true });
    const condor = buildPresetLegs("IRON_CONDOR", "SPY", 600, day, [contract(610)], [contract(590, "put")]);
    expect(condor.map((l) => l.strike)).toEqual([570, 590, 610, 630]);
    expect(condor.map((l) => l.entry_price)).toEqual([0, 1.25, 1.25, 0]);
  });

  it("跨式取同一行权价，宽跨式分居两端，错标的和错到期日不载入", () => {
    const calls = [contract(599), contract(620), { ...contract(600), expiration: "2026-12-11" }];
    const puts = [
      contract(620, "put"),
      contract(589, "put"),
      { ...contract(600, "put"), underlying: "NVDA" },
    ];
    const a = buildPresetLegs("STRADDLE", "SPY", 600, day, calls, puts);
    const b = buildPresetLegs("STRANGLE", "SPY", 600, day, calls, puts);
    expect(a.map((l) => l.strike)).toEqual([620, 620]);
    expect(b.map((l) => l.strike)).toEqual([620, 589]);
  });

  it("仅改数量可保留报价，改合约身份则清空原入场价和隐含波动率", () => {
    const leg = buildPresetLegs("SINGLE", "SPY", 600, day, [contract(600)])[0];
    expect(patchEditableLabLeg(leg, { contracts: 3 })).toMatchObject({ entry_price: 1.25, iv: 0.32 });
    for (const change of [{ strike: 601 }, { expiration: "2026-12-24" }, { option_type: "put" as const }]) {
      expect(patchEditableLabLeg(leg, change)).toMatchObject({ entry_price: 0, iv: 0, assumed: true });
    }
  });

  it("保留三位小数的行权价，拒绝与原合约代码矛盾的模板", () => {
    const leg = normalizeLabLeg({ ...contract(415.125), entry_price: 1.25 }, "SPY", day);
    expect(leg.strike).toBe(415.125);
    expect(validateCombination([leg], "SPY", day)).toBeNull();
    const wrong = normalizeLabLeg({ ...leg, strike: 410 }, "SPY", day);
    expect(validateCombination([wrong], "SPY", day)).toContain("不符");
  });
});
