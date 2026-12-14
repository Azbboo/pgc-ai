import { describe, expect, it } from "vitest";
import { formatIntelText, indexLabel } from "../warRoomFormat";

describe("Chinese market intelligence labels", () => {
  it("keeps the supplied Chinese regime or translates the index code", () => {
    expect(indexLabel("BEAR")).toBe("指数偏弱");
    expect(indexLabel("BULL")).toBe("指数偏强");
    expect(indexLabel("单边熊市破位")).toBe("单边熊市破位");
    expect(indexLabel("PENDING")).toBe("指数待确认");
  });

  it("localizes embedded market context without changing names or figures", () => {
    expect(formatIntelText("主升（BEAR） 涨幅 +3.10%（催化强度：HIGH）"))
      .toBe("主升（指数偏弱） 涨幅 +3.10%（催化强度：强）");
    expect(formatIntelText("HIGH TECH（催化强度：MEDIUM）")).toBe("HIGH TECH（催化强度：中）");
  });
});
