import { readFileSync, readdirSync } from "node:fs";
import { resolve, sep } from "node:path";
import { describe, expect, it } from "vitest";
import { LIGHT_THEMES, OPTIC_THEMES, THEME_META } from "../themeRegistry";
import { getThemeColors } from "../themeColors";

const src = resolve(__dirname, "../..");
const css = readFileSync(resolve(src, "app/tokens.css"), "utf8");

function declarations(selector: string) {
  const block = css.split("\n" + selector + " {")[1]?.split("}")[0];
  if (!block) throw new Error("Missing selector " + selector);
  return Object.fromEntries(Array.from(block.matchAll(/--([\w-]+):\s*([^;]+);/g), ([, name, value]) => [name, value]));
}

function themeTokens(theme: string) {
  return declarations('[data-optic="' + theme + '"]');
}

function channels(value: string) {
  return value.slice(1).match(/../g)!.map((hex) => parseInt(hex, 16)).join(" ");
}

function luminance(color: string) {
  const rgb = color.startsWith("#")
    ? color.slice(1).match(/../g)!.map((hex) => parseInt(hex, 16))
    : color.split(/\s+/).map(Number);
  const [r, g, b] = rgb.map((n) => n / 255).map((n) =>
    n <= 0.04045 ? n / 12.92 : ((n + 0.055) / 1.055) ** 2.4
  );
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrast(ink: string, background: string) {
  const a = luminance(ink);
  const b = luminance(background);
  return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
}

describe("Precision Desk 调色板", () => {
  it("生产代码不再使用旧版强调色或固定深色按钮文字", () => {
    const forbidden = /text-slate-950|#(?:5e6ad2|7c86ff|6366f1|2864d9)/i;
    const files = readdirSync(src, { recursive: true, encoding: "utf8" }).filter((file) =>
      /\.(?:tsx?|css)$/.test(file) && !file.split(sep).includes("__tests__") && !/\.(test|spec)\./.test(file)
    );
    const violations = files.filter((file) => forbidden.test(readFileSync(resolve(src, file), "utf8")));
    expect(violations).toEqual([]);
  });

  it.each([
    ["midnight", "#04131d", "#1c1406"],
    ["oled", "#030b12", "#140e04"],
    ["daylight", "#ffffff", "#ffffff"],
    ["amber", "#1a1102", "#1a1102"],
    ["abyss", "#051126", "#1a1103"],
    ["slate", "#0f1115", "#181002"],
    ["paper", "#ffffff", "#ffffff"],
    ["celadon", "#ffffff", "#ffffff"],
  ] as const)("%s 控件与面板文字满足正文对比度", (theme, controlInk, goldInk) => {
    const local = themeTokens(theme);
    expect(local["control-ink"]).toBe(controlInk);
    expect(local["gold-ink"]).toBe(goldInk);
    const tokens = { ...themeTokens("midnight"), ...local };
    expect(contrast(controlInk, tokens["control-rgb"])).toBeGreaterThanOrEqual(4.5);
    expect(contrast(goldInk, tokens["gold-rgb"])).toBeGreaterThanOrEqual(4.5);
    for (const name of ["gold", "ink-1", "ink-2", "up", "down"]) {
      expect(contrast(tokens[name], tokens["bg-panel"]), name).toBeGreaterThanOrEqual(4.5);
    }
  });

  it.each(OPTIC_THEMES)("%s 色卡、画布和样式的表面、主色与反转涨跌色一致", (theme) => {
    const tokens = { ...themeTokens("midnight"), ...themeTokens(theme) };
    const { swatch } = THEME_META[theme];
    expect(swatch.app).toBe(tokens["bg-app"]);
    expect(swatch.panel).toBe(tokens["bg-panel"]);
    expect(channels(swatch.control)).toBe(tokens["control-rgb"]);
    expect(swatch.gold).toBe(tokens.gold);
    const greenUp = '[data-color-scheme="green-up"]';
    const override = declarations((theme === "midnight" || theme === "oled" ? "" : '[data-optic="' + theme + '"]') + greenUp);
    expect(override).toMatchObject({
      up: tokens.down, down: tokens.up, "up-rgb": tokens["down-rgb"], "down-rgb": tokens["up-rgb"],
    });
    for (const scheme of ["red-up", "green-up"] as const) {
      const palette = getThemeColors(theme, scheme);
      const values = scheme === "red-up" ? tokens : { ...tokens, ...override };
      expect(palette).toMatchObject({
        bgApp: values["bg-app"], panelBg: values["bg-panel"], chartBg: values["chart-bg"],
        subtleBg: values["bg-subtle"], ink1: values["ink-1"], ink2: values["ink-2"],
        up: values.up, down: values.down, gold: values.gold, optic: values.optic, purple: values.purple,
      });
      for (const name of ["up", "down", "gold", "optic", "purple"] as const) {
        const rgb = values[name + "-rgb"];
        expect(channels(palette[name])).toBe(rgb);
        expect(palette[`${name}Rgba`](0.4)).toBe(`rgba(${rgb.replaceAll(" ", ", ")}, 0.4)`);
      }
      for (const name of ["bg-app", "bg-rail", "bg-panel", "bg-subtle", "ink-1", "ink-2"]) {
        expect(channels(values[name])).toBe(values[name + "-rgb"]);
      }
      expect(contrast(values.up, values["bg-panel"])).toBeGreaterThanOrEqual(4.5);
      expect(contrast(values.down, values["bg-panel"])).toBeGreaterThanOrEqual(4.5);
    }
  });

  it("日间图表、按钮与情绪色使用相同的深琥珀色", () => {
    const day = themeTokens("daylight");
    const palette = getThemeColors("daylight", "red-up");
    expect(palette.gold).toBe("#b45309");
    expect(palette.goldRgba(0.4)).toBe("rgba(180, 83, 9, 0.4)");
    expect(day.gold).toBe(palette.gold);
    expect(day["brand-end"]).toBe(palette.gold);
    expect(day["gold-rgb"]).toBe("180 83 9");
    expect(day["mood-rgb"]).toBe(day["gold-rgb"]);
  });

  it.each(LIGHT_THEMES)("%s 管理后台选中标题在侧栏渐变最深处仍满足正文对比度", (theme) => {
    const admin = readFileSync(resolve(src, "components/admin/admin.module.css"), "utf8");
    const mix = admin.match(/data-tone="light"\]\) \.links a\[aria-current\] b\s*\{[^}]*var\(--optic\) (\d+)%/);
    const tint = admin.match(/\.links a\[aria-current\]\s*\{[^}]*linear-gradient\([^}]*?var\(--optic-rgb\)\/([\d.]+)/);
    expect(mix).toBeTruthy();
    expect(tint).toBeTruthy();
    const day = themeTokens(theme);
    const blend = (background: string, weight: number) => {
      const base = background.split(" ").map(Number);
      return day["optic-rgb"].split(" ").map((channel, i) =>
        Math.round(Number(channel) * weight + base[i] * (1 - weight))
      ).join(" ");
    };
    const ink = blend(day["ink-1-rgb"], Number(mix![1]) / 100);
    const fill = blend(day["bg-rail-rgb"], Number(tint![1]));
    expect(contrast(ink, fill)).toBeGreaterThanOrEqual(4.5);
  });
});
