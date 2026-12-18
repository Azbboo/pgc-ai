import { interpolateRgb, rgb } from "d3";
import type { ThemePalette } from "@/lib/themeColors";

function mix(base: string, color: string, amount: number) {
  return rgb(interpolateRgb(base, color)(amount)).formatHex();
}

function luminance(value: string) {
  const { r, g, b } = rgb(value);
  const [red, green, blue] = [r, g, b].map((c) => {
    const v = c / 255;
    return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * red + 0.7152 * green + 0.0722 * blue;
}

export function heatTileColors(pct: number, pal: ThemePalette, drvClass?: string) {
  const meta = drvClass === "meta";
  const hue = meta ? pal.purple : pct > 0 ? pal.up : pal.down;
  const strength = meta ? 0.72 : pct >= 9.5 ? 0.94 : pct >= 5 ? 0.72 : pct > 0 ? 0.44 : pct <= -4 ? 0.88 : 0.56;
  let top = mix(pal.subtleBg, hue, strength);
  // Check the darker end for dark text, or the brighter end for white text.
  // Both stops are opaque, with a margin for pixel rounding.
  if (pal.isLight && strength < 0.7 && (luminance(top) + 0.05) / (luminance(pal.ink1) + 0.05) >= 4.8) {
    return { top, bottom: mix(top, "#ffffff", 0.18), ink: pal.ink1 };
  }
  while (luminance(top) > 0.16) top = mix(top, "#000000", 0.08);
  return { top, bottom: mix(top, "#000000", 0.16), ink: "#ffffff" };
}

export function sankeyLabelColors(pal: ThemePalette) {
  return { fill: pal.panelBg, name: pal.ink1, amount: mix(pal.ink2, pal.ink1, 0.24) };
}
