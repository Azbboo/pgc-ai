import { describe, expect, it } from "vitest";
import { getThemeColors } from "../themeColors";

describe("getThemeColors", () => {
  it("returns red-up / green-down defaults for midnight and daylight", () => {
    const midRed = getThemeColors("midnight", "red-up");
    expect(midRed.up).toBe("#f23645");
    expect(midRed.down).toBe("#089981");
    expect(midRed.upRgba(0.5)).toBe("rgba(242, 54, 69, 0.5)");
    expect(midRed.downRgba(0.5)).toBe("rgba(8, 153, 129, 0.5)");

    const dayRed = getThemeColors("daylight", "red-up");
    expect(dayRed.isLight).toBe(true);
    expect(dayRed.up).toBe("#e11d48");
    expect(dayRed.down).toBe("#059669");
  });

  it("swaps up and down tokens cleanly when colorScheme is green-up", () => {
    const midGreen = getThemeColors("midnight", "green-up");
    expect(midGreen.up).toBe("#089981");
    expect(midGreen.down).toBe("#f23645");
    expect(midGreen.upRgba(0.25)).toBe("rgba(8, 153, 129, 0.25)");
    expect(midGreen.downRgba(0.25)).toBe("rgba(242, 54, 69, 0.25)");

    const dayGreen = getThemeColors("daylight", "green-up");
    expect(dayGreen.up).toBe("#059669");
    expect(dayGreen.down).toBe("#e11d48");
    expect(dayGreen.upRgba(0.4)).toBe("rgba(5, 150, 105, 0.4)");
    expect(dayGreen.downRgba(0.4)).toBe("rgba(225, 29, 72, 0.4)");
  });
});
