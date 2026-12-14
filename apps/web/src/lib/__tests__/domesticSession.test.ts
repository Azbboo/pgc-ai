import { describe, expect, it } from "vitest";
import { calendarState, cnSession, expectedClose, nextSession, preparationDate } from "../domesticSession";
import { isAshareIntradayWindow } from "../klineHelpers";
import { startView } from "@/components/workstation/dayBrief";

const cn = (time: string) => new Date("2026-11-23T" + time + ":00+08:00");
describe("沪深交易工作日", () => {
  it("交易所休市、周末和未确认年份不冒充实时交易日", () => {
    expect(calendarState("2026-02-30")).toBe("unknown");
    expect(nextSession("2026-02-13")).toBe("2026-02-24");
    expect(nextSession("2026-10-08", -1)).toBe("2026-09-30");
    expect(nextSession("2026-12-31")).toBe("2027-01-04");
    expect(nextSession("2027-12-31")).toBeNull();
    const closed = new Date("2026-10-06T09:20:00+08:00");
    expect(cnSession(closed).phase).toBe("休市");
    expect(startView("session", closed)).toEqual({ watchPanel: "overview" });
    expect(startView("chart", closed)).toEqual({ watchPanel: "chart" });
    expect(isAshareIntradayWindow(closed)).toBe(false);
    expect(isAshareIntradayWindow(new Date("2027-01-05T10:00:00+08:00"))).toBe(true);
  });
  it("区分竞价、开盘和尾盘核验", () => {
    for (const [hhmm, label] of Object.entries({
      "09:14": "盘前",
      "09:15": "竞价",
      "09:24": "竞价",
      "09:25": "等待开盘",
      "09:30": "早盘",
      "11:30": "午间",
      "13:00": "午盘",
      "14:30": "尾盘",
      "14:57": "收盘竞价",
      "15:00": "盘后",
    }))
      expect(cnSession(cn(hhmm)).phase).toBe(label);
    expect(preparationDate(cn("09:14"))).toBe("2026-11-23");
    expect(preparationDate(cn("14:30"))).toBe("2026-11-24");
    expect(expectedClose(cn("15:04"))).toBe("2026-11-20");
    expect(expectedClose(cn("15:05"))).toBe("2026-11-23");
    expect(isAshareIntradayWindow(cn("12:25"))).toBe(false);
  });
});
