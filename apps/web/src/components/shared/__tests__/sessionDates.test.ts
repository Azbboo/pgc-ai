import { describe, expect, it } from "vitest";
import { auctionSessions, calendarPosition, cellsForMonth, moveSession, sessionList } from "../sessionDates";

describe("交易日历", () => {
  const days = sessionList([
    "2026-12-01",
    "2026-11-30",
    "2026-12-02",
    "2026-12-04",
    "2026-11-27",
    "2026-11-25",
    "2026-12-02",
    "2026-02-30",
  ]);
  it("交易日按日期去重，键盘从月初跨过周末与缺失记录", () => {
    expect(days).toHaveLength(6);
    expect(moveSession(days, "2026-12-01", "ArrowLeft")).toBe("2026-11-30");
    expect(moveSession(days, "2026-11-27", "ArrowDown")).toBe("2026-12-04");
    expect(moveSession(days, "2026-12-02", "ArrowUp")).toBe("2026-11-25");
    expect(moveSession(days, "2026-11-25", "ArrowLeft")).toBeUndefined();
    expect(moveSession(days, "2026-11-30", "PageDown")).toBe("2026-12-04");
    expect(moveSession(days, "2026-12-04", "PageUp")).toBe("2026-11-25");
    expect(moveSession(days, "2026-12-01", "Home")).toBe("2026-11-30");
    expect(moveSession(days, "2026-12-01", "Home", true)).toBe("2026-11-25");
    expect(moveSession(days, "2026-11-30", "End")).toBe("2026-12-04");
    expect(cellsForMonth("2026-12-04").column).toBe(2);
  });
  it("未定格仍能核对盘前计划，未发布的日历不凭星期推测开市", () => {
    const sessions = auctionSessions(["2019-02-01", "2026-12-16"], "2026-12-14");
    expect(sessions.at(-1)).toBe("2026-12-14");
    expect(sessions).not.toContain("2026-12-12");
    expect(sessions).toContain("2019-02-01");
    expect(sessions).not.toContain("2019-02-04");
  });
  it("按弹窗实测宽高对齐按钮并适应较窄、较矮和移动的可视区域", () => {
    const viewport = { left: 0, top: 0, width: 1280, height: 720 };
    const anchor = { left: 820, right: 1070, top: 68, bottom: 100 };
    expect(calendarPosition(anchor, 362, 460, viewport, true)).toEqual({ left: 708, top: 108 });
    expect(calendarPosition({ ...anchor, top: 610, bottom: 642 }, 362, 460, viewport, false)).toEqual({
      left: 820,
      top: 142,
    });
    expect(calendarPosition(anchor, 304, 320, { left: 28, top: 60, width: 320, height: 336 }, true)).toEqual({
      left: 36,
      top: 68,
    });
  });
});
