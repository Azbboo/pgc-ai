import { readFileSync, readdirSync } from "node:fs";
import { resolve, sep } from "node:path";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AdvisorFallbackNotice } from "@/components/advisor/AdvisorFallbackNotice";
import { heatTileColors, sankeyLabelColors } from "@/components/echelon/echelonPalette";
import { buildThemeQuadrantPalette } from "@/components/theme/themeQuadrantLayout";
import { ScreenerQuadrantSvg } from "@/components/screener/ScreenerQuadrantSvg";
import { buildScreenerQuadrantLayout, buildScreenerQuadrantPalette } from "@/components/screener/screenerQuadrantLayout";
import { ChartLevel } from "@/components/workstation/ChartLevel";
import type { StrategyArenaPickItem, StrategyQuadrantSpec } from "@/types/terminal";
import { subthemeStageMeta } from "../crossMarketApi";
import { setups } from "@/components/agent/pickSetup";
import { LIGHT_THEMES, OPTIC_THEMES, THEME_META } from "../themeRegistry";
import { getThemeColors, normalizeCanvasColor } from "../themeColors";

const src = resolve(__dirname, "../..");
const css = readFileSync(resolve(src, "app/tokens.css"), "utf8");
const skins = readFileSync(resolve(src, "app/skins.css"), "utf8");
const schemes = ["red-up", "green-up"] as const;
const variants = OPTIC_THEMES.flatMap((theme) => schemes.map((scheme) => [theme, scheme] as const));

function declarations(selector: string, source = css) {
  const block = source.split("\n" + selector + " {")[1]?.split("}")[0];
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

function mix(overlay: string, base: string, weight: number) {
  const values = (c: string) => (c.startsWith("#") ? channels(c) : c).split(" ").map(Number);
  const background = values(base);
  return values(overlay).map((n, i) => Math.round(n * weight + background[i] * (1 - weight))).join(" ");
}

function renderQuadrant(pal: ReturnType<typeof buildScreenerQuadrantPalette>, isLight: boolean) {
  const quadrant: StrategyQuadrantSpec = {
    x_label: "涨幅", y_label: "量比", sweet_label: "甜区", sweet_x: [3, 8], sweet_y: [1, 5],
  };
  const item: StrategyArenaPickItem = {
    symbol: "600410.SH", code: "600410", name: "样本", industry: "样本行业", price: 98.95,
    pct_chg: 6, amount_yi: 20, score: 88, grade: "A", rank_idx: 1, emotion_stage: "start",
    emotion_temp: 60, sector_zt_count: 4, signal_tag: "示例", reason_brief: "示例", factors: {},
    quadrant: { x: 6, y: 3, size: 7, sweet: true },
    levels: { strike_low: 92, strike_high: 96, stop_price: 90, target_price: 110, rr_ratio: 2, ma5: 95, ma10: 94 },
  };
  const chart = buildScreenerQuadrantLayout({
    visibleItems: [item], allItems: [item], quadrant, tall: false, isLarge: false,
  });
  return renderToStaticMarkup(React.createElement(ScreenerQuadrantSvg, {
    chart, quadrant, pal, isLight, idPrefix: "sample", svgRef: { current: null },
    activeItem: item, hovered: null, inPoolSet: new Set<string>(),
    onHover: vi.fn(), onSelectStock: vi.fn(), onContextMenu: vi.fn(),
  }));
}

describe("实盘图表焦点与文字", () => {
  beforeEach(() => { vi.stubGlobal("React", React); });
  afterEach(() => { vi.unstubAllGlobals(); });

  it.each(OPTIC_THEMES)("%s 备援提示在金色浅底上保持高对比度正文", (theme) => {
    const html = renderToStaticMarkup(React.createElement(AdvisorFallbackNotice, {
      state: { fallbackUsed: true, fallbackNotice: "已切换至备援模型" },
    }));
    expect(html).toContain("text-ink1");
    expect(html).not.toContain("text-gold");
    expect(html).toContain("border-l-2");
    expect(html).toContain("bg-gold/10");
    const tokens = { ...themeTokens("midnight"), ...themeTokens(theme) };
    const background = mix(tokens["gold-rgb"], tokens["bg-panel"], 0.1);
    expect(contrast(tokens["ink-1"], background)).toBeGreaterThanOrEqual(13.6);
  });

  it.each(variants)("%s %s 细分赛道与初动徽章在面板和选中底色上保持可读", (theme, scheme) => {
    const t = { ...themeTokens("midnight"), ...themeTokens(theme) };
    const classes = (["EARLY_IGNITION", "FERMENTING", "CROWDED", "NEUTRAL"] as const)
      .map((stage) => subthemeStageMeta(stage).className);
    classes.push(setups.find((s) => s.key === "EARLY_LURK")!.badgeClass);
    for (const base of [t["bg-panel"], t["bg-subtle"]]) {
      for (const badge of classes) {
        expect(badge).toContain("text-ink1");
        const tint = badge.match(/bg-(gold|optic|purpleWarn)\/(\d+)/);
        const fill = tint ? mix(t[tint[1].replace("purpleWarn", "purple") + "-rgb"], base, Number(tint[2]) / 100) : t["bg-subtle"];
        expect(contrast(t["ink-1"], fill)).toBeGreaterThanOrEqual(4.5);
      }
      for (const key of scheme === "red-up" ? ["up", "down"] : ["down", "up"]) {
        expect(contrast(mix(t[key], t["ink-1"], 0.76), base)).toBeGreaterThanOrEqual(4.5);
      }
    }
  });

  it("装饰投影排除焦点按钮，调价键盘轮廓在七套画布上均清晰", () => {
    const resets = Array.from(skins.matchAll(/([^{}]+)\{([^{}]+)\}/g))
      .filter(([, selector, body]) => selector.includes(".pgc-surface") && selector.includes("button")
        && /box-shadow:\s*none/.test(body));
    expect(resets.length).toBeGreaterThan(0);
    for (const [, selector] of resets) expect(selector).toContain(":not(:focus)");
    const keycap = skins.match(/\[data-optic="console"\] :is\(\.desk-button,[^{]+\{[^}]+\}/)?.[0];
    expect(keycap).toContain(":not(:focus)");
    expect(keycap).toContain("box-shadow: inset");
    for (const label of ["观察上沿", "防守价"]) {
      const html = renderToStaticMarkup(React.createElement(ChartLevel, {
        line: { id: label, label, price: 100, tone: "text-gold" }, y: 60, labelY: 60,
        layerHeight: 200, project: vi.fn(), toPrice: vi.fn(), preview: vi.fn(),
      }));
      const button = html.match(/<button\b[^>]*>/)?.[0];
      expect(button).toContain(label);
      expect(button).toContain("focus:ring-2");
      expect(button).toContain("focus-visible:outline-2");
      expect(button).toContain("focus-visible:outline-ink1");
    }
    for (const theme of OPTIC_THEMES) {
      const pal = getThemeColors(theme);
      expect(contrast(pal.ink1, pal.chartBg)).toBeGreaterThanOrEqual(4.5);
    }
  });

  it.each(variants)("%s %s 选股活动坐标底块和四角分区的实际填色满足对比度", (theme, scheme) => {
    const pal = buildScreenerQuadrantPalette(theme, scheme);
    const svg = renderQuadrant(pal, getThemeColors(theme, scheme).isLight);
    const pairs = Array.from(svg.matchAll(/<rect\b([^>]*)><\/rect><text\b([^>]*)>(6\.0|3\.0)<\/text>/g));
    expect(pairs.map(([, , , value]) => value)).toEqual(["6.0", "3.0"]);
    const fill = (attrs: string) => attrs.match(/\bfill="([^"]+)"/)?.[1] ?? "";
    for (const [, rect, text] of pairs) {
      expect(fill(rect)).toBe(pal.optic);
      expect(contrast(fill(text), fill(rect))).toBeGreaterThanOrEqual(4.5);
    }

    const zones = svg.match(/<g\b([^>]*)>(<text\b[^>]*>⌜ .*?)<\/g>/);
    const labels = Array.from(zones?.[2].matchAll(/<text\b([^>]*)>/g) ?? []);
    expect(labels).toHaveLength(4);
    const stops = Array.from(svg.matchAll(/<stop\b[^>]*stop-color="([^"]+)"/g), ([, color]) => color);
    expect(stops).toEqual([pal.bgStart, pal.bgEnd]);
    // Top right and bottom left have an additional translucent layer over the gradient.
    const tints = Array.from(svg.matchAll(/<rect\b([^>]*)>/g), ([, attrs]) => fill(attrs)).slice(1, 3);
    expect(tints).toEqual([pal.quadTintAlt, pal.quadTintAlt]);
    for (const [index, [, attrs]] of labels.entries()) {
      const ink = fill(attrs) || fill(zones![1]);
      for (const stop of stops) {
        const tint = tints[index - 1];
        const bg = tint ? normalizeCanvasColor(tint, "", stop) : stop;
        const fg = normalizeCanvasColor(ink, "", bg);
        expect(contrast(fg, bg), "分区 " + index).toBeGreaterThanOrEqual(4.5);
      }
    }
  });
});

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
    ["amber", "#1a1102", "#1a1102"],
    ["console", "#05141c", "#1a0d02"],
    ["daylight", "#ffffff", "#ffffff"],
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

  it.each([
    ["midnight", 6, 5, 4], ["oled", 0, 0, 2], ["amber", 8, 6, 5], ["console", 4, 3, 4],
    ["daylight", 12, 8, 7], ["paper", 2, 2, 5], ["celadon", 10, 7, 6],
  ] as const)("%s 卡片、次级控件、留白和景深互不覆盖", (id, radius, subtle, gap) => {
    const defaults = declarations(":root", skins);
    const skin = { ...defaults, ...declarations('[data-optic="' + id + '"]', skins) };
    expect(skin["card-radius"]).toBe(radius + "px");
    expect(skin["subtle-radius"]).toBe(subtle + "px");
    expect(skin["desk-round"]).toBe("var(--card-radius)");
    expect(skin["desk-gap"]).toBe(gap + "px");
    expect(skin["panel-shadow"] === "none").toBe(id === "oled" || id === "paper");
    expect(skin["desk-light"] === "none").toBe(id === "oled" || id === "paper");
    expect(skin["panel-blur"]).toBe(id === "daylight" ? "blur(14px) saturate(135%)" : "none");
    expect(skin["font-display"]).toBe(id === "amber" || id === "paper" ? "var(--font-serif-display)"
      : id === "oled" || id === "console" ? "var(--font-mono)" : "var(--font-sans)");
  });

  it("工业控台的点阵限于背景，三档留白和顶光独立于画布", () => {
    const skin = declarations('[data-optic="console"]', skins);
    expect(skin["display-spacing"]).toBe("0.03em");
    expect(skin["header-bg"]).toBe("#111316");
    expect(skin["desk-light"]).toContain("radial-gradient(circle at 1px 1px");
    expect(skin["panel-shadow"]).toContain("inset 0 1px 0 rgb(255 255 255 / 12%)");
    expect(skins).toContain('[data-optic="console"] body { background-size: auto, 20px 20px; }');
    for (const [density, gap] of [["compact", "3px"], ["relaxed", "6px"]]) {
      expect(declarations(`[data-optic="console"][data-density="${density}"]`, skins)["desk-gap"]).toBe(gap);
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
    for (const scheme of schemes) {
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

  it.each(OPTIC_THEMES)("%s 梯队热力图整条渐变和三列流向标签保持清晰", (theme) => {
    for (const scheme of schemes) {
      const pal = getThemeColors(theme, scheme);
      for (const pct of [1, 6, 10, -2, -8, "meta"] as const) {
        const tile = pct === "meta" ? heatTileColors(3, pal, "meta") : heatTileColors(pct, pal);
        for (const stop of [0, 0.25, 0.5, 0.75, 1]) {
          expect(contrast(tile.ink, mix(tile.top, tile.bottom, stop)), scheme + "/" + pct).toBeGreaterThanOrEqual(4.5);
        }
      }
      const { fill, name, amount } = sankeyLabelColors(pal);
      expect(fill).toMatch(/^#[0-9a-f]{6}$/);
      expect(contrast(name, fill)).toBeGreaterThanOrEqual(6);
      expect(contrast(amount, fill)).toBeGreaterThanOrEqual(6);
    }
  });

  it.each(variants)("%s %s 主线和选股象限的坐标、标签和分时价保持对比度", (theme, scheme) => {
    const p = getThemeColors(theme, scheme);
    for (const build of [buildThemeQuadrantPalette, buildScreenerQuadrantPalette]) {
      const quad = build(theme, scheme);
      expect(quad).toMatchObject({ up: p.up, down: p.down, bgStart: p.chartBg, bgEnd: p.bgApp });
      for (const bg of [quad.bgStart, quad.bgEnd]) {
        for (const ink of [quad.axis, quad.ink, p.optic]) {
          expect(contrast(ink, bg), ink + " on " + bg).toBeGreaterThanOrEqual(4.5);
        }
      }
    }
  });

  it("主线缺值和选股悬浮说明在深色浮层上使用浅字", () => {
    const themeSvg = readFileSync(resolve(src, "components/theme/ThemeQuadrantSvg.tsx"), "utf8");
    const screenerSvg = readFileSync(resolve(src, "components/screener/ScreenerQuadrantSvg.tsx"), "utf8");
    const missing = themeSvg.match(/hovered\.pct_chg == null \? "(#[\da-f]{6})"/)?.[1];
    expect(missing).toBe("#cbd5e1");
    expect(screenerSvg.slice(screenerSvg.indexOf("fill={pal.tooltipBg}"))).not.toContain("pal.axis");
    for (const theme of LIGHT_THEMES) {
      for (const build of [buildThemeQuadrantPalette, buildScreenerQuadrantPalette]) {
        expect(contrast(missing!, build(theme).tooltipBg)).toBeGreaterThan(10);
      }
    }
  });

  it("分时价使用各主题的高对比蓝色", () => {
    const workstation = resolve(src, "components/workstation");
    expect(readFileSync(resolve(workstation, "MinuteChart.tsx"), "utf8")).toContain('className="text-optic">分时价');
    for (const file of readdirSync(workstation, { recursive: true, encoding: "utf8" })) {
      if (file.endsWith(".tsx") && !file.includes("__tests__")) {
        expect(readFileSync(resolve(workstation, file), "utf8"), file).not.toContain("text-sky-400");
      }
    }
  });

  it.each(variants)("%s %s 后台五种状态在面板最深叠色下满足正文对比度", (theme, scheme) => {
    const quality = readFileSync(resolve(src, "components/admin/quality/quality.module.css"), "utf8");
    const tokens = { ...themeTokens("midnight"), ...themeTokens(theme) };
    const light = THEME_META[theme].tone === "light";
    const prefix = ':global([data-tone="light"]) ';
    const rule = (selector: string) => {
      const lines = quality.split("\n");
      const find = (key: string) => lines.find((line) => line.startsWith(key + " {"));
      return (light && find(prefix + selector)) || find(selector) || "";
    };
    const weight = (line: string) => Number(line.match(/var\(--accent\) (\d+)%/)?.[1]) / 100;
    expect(rule(".state")).toContain("color:var(--state-ink)");
    const inkRatio = weight(rule(".panel [data-state]"));
    const radial = weight(quality.split("background:radial-gradient(")[1].split("}")[0]);
    const badge = weight(rule(".top .state"));
    expect([inkRatio, radial, badge]).toEqual([light ? 0.62 : 0.78, 0.09, 0.11]);
    const pal = getThemeColors(theme, scheme);
    const panels = [pal.panelBg];
    if (theme === "daylight") {
      expect(declarations('[data-optic="daylight"]', skins)["panel-bg"]).toBe("rgb(255 255 255 / 88%)");
      panels.push(mix(pal.panelBg, pal.bgApp, 0.88));
    }
    for (const state of ["error", "attention", "unknown", "pass", "idle"]) {
      const raw = rule(".panel [data-state=" + state + "]").match(/--accent:([^\s;}]+)/)?.[1] ?? "";
      const key = raw.match(/var\(--([-\w]+)\)/)?.[1];
      const accent = key ? tokens[key] : raw;
      expect(accent, state).toMatch(/^(?:#[\da-f]{6}|\d+ \d+ \d+)$/);
      const ink = mix(accent, tokens["ink-1"], inkRatio);
      for (const panel of panels) {
        const backdrop = mix(accent, panel, radial);
        expect(contrast(ink, mix(accent, backdrop, badge)), state).toBeGreaterThanOrEqual(4.5);
      }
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

  it.each(variants)("%s %s 管理后台选中标题在侧栏渐变最深处仍满足正文对比度", (theme, scheme) => {
    const admin = readFileSync(resolve(src, "components/admin/admin.module.css"), "utf8");
    const mix = admin.match(/data-tone="light"\]\) \.links a\[aria-current\] b\s*\{[^}]*var\(--optic\) (\d+)%/);
    const tint = admin.match(/\.links a\[aria-current\]\s*\{[^}]*linear-gradient\([^}]*?var\(--optic-rgb\)\/([\d.]+)/);
    expect(mix).toBeTruthy();
    expect(tint).toBeTruthy();
    const day = { ...themeTokens("midnight"), ...themeTokens(theme) };
    const pal = getThemeColors(theme, scheme);
    const blend = (background: string, weight: number) => {
      const base = background.split(" ").map(Number);
      return day["control-rgb"].split(" ").map((channel, i) =>
        Math.round(Number(channel) * weight + base[i] * (1 - weight))
      ).join(" ");
    };
    const ink = pal.isLight ? blend(day["ink-1-rgb"], Number(mix![1]) / 100) : day["control-rgb"];
    const fill = blend(day["bg-rail-rgb"], Number(tint![1]));
    expect(contrast(ink, fill)).toBeGreaterThanOrEqual(4.5);
  });

  it.each(variants)("%s %s 真实混色前景在面板、悬停、8.5%/10% 选中、8% 同向底与脉冲首中末帧均满足 >= 4.5:1", (theme, scheme) => {
    const globalsCss = readFileSync(resolve(src, "app/globals.css"), "utf8");
    const quoteListCss = readFileSync(resolve(src, "components/workstation/QuoteList.module.css"), "utf8");
    const chartDeskCss = readFileSync(resolve(src, "components/workstation/ChartDesk.module.css"), "utf8");
    const pickListTsx = readFileSync(resolve(src, "components/agent/WarRoomPickList.tsx"), "utf8");
    const tokens = { ...themeTokens("midnight"), ...themeTokens(theme) };
    const greenUp = '[data-color-scheme="green-up"]';
    const override = scheme === "green-up"
      ? declarations((theme === "midnight" || theme === "oled" ? "" : '[data-optic="' + theme + '"]') + greenUp)
      : {};
    const t = { ...tokens, ...override };
    const directionTone = parseFloat(t["direction-tone"] || "100%") / 100;
    const upInk = mix(t.up, t["ink-1"], directionTone);
    const downInk = mix(t.down, t["ink-1"], directionTone);

    const sel85Match = quoteListCss.match(/rgb\(var\(--control-rgb\)\s*\/\s*([\d.]+)%\)/);
    const sel85Weight = sel85Match ? Number(sel85Match[1]) / 100 : 0.085;
    expect(sel85Match, "QuoteList 8.5% selected rule").toBeTruthy();

    const sel10Match = pickListTsx.match(/bg-optic\/(\d+)/);
    const sel10Weight = sel10Match ? Number(sel10Match[1]) / 100 : 0.1;
    expect(sel10Match, "WarRoomPickList 10% selected rule").toBeTruthy();

    const parseDirectionTintAlpha = (source: string) => {
      const up = source.match(/\.price:global\(\.text-up\)\s+\.percent\s*\{[^}]*rgb\(var\(--up-rgb\)\s*\/\s*([\d.]+)\)/);
      const down = source.match(/\.price:global\(\.text-down\)\s+\.percent\s*\{[^}]*rgb\(var\(--down-rgb\)\s*\/\s*([\d.]+)\)/);
      return { upAlpha: up ? Number(up[1]) : NaN, downAlpha: down ? Number(down[1]) : NaN };
    };
    const { upAlpha, downAlpha } = parseDirectionTintAlpha(chartDeskCss);
    expect(Number.isFinite(upAlpha), "ChartDesk --up-rgb tint rule").toBe(true);
    expect(Number.isFinite(downAlpha), "ChartDesk --down-rgb tint rule").toBe(true);

    const panelSurfaces = [t["bg-panel"]];
    if (theme === "daylight") {
      panelSurfaces.push(mix(t["bg-panel"], t["bg-app"], 0.88));
    }

    for (const kfName of ["tick-flash-up", "tick-flash-down"]) {
      const startIdx = globalsCss.indexOf(`@keyframes ${kfName}`);
      expect(startIdx, kfName).toBeGreaterThanOrEqual(0);
      let depth = 0;
      let endIdx = startIdx;
      for (let i = globalsCss.indexOf("{", startIdx); i < globalsCss.length; i++) {
        if (globalsCss[i] === "{") depth++;
        else if (globalsCss[i] === "}") {
          depth--;
          if (depth === 0) { endIdx = i + 1; break; }
        }
      }
      const kfBody = globalsCss.slice(startIdx, endIdx);
      const stops = kfBody.match(/(?:\d+(?:\.\d+)?%|from|to)\s*\{[^}]*\}/g) ?? [];
      expect(stops.length, `${kfName} stops`).toBeGreaterThanOrEqual(2);
      const bgDecls = Array.from(kfBody.matchAll(/background(?:-color)?\s*:\s*([^;]+)/gi), (m) => m[1].trim());
      expect(bgDecls.length, `${kfName} bg decls`).toBeGreaterThanOrEqual(stops.length);
      for (const val of bgDecls) expect(val, `${kfName} backdrop must stay transparent`).toBe("transparent");
    }

    for (const surface of panelSurfaces) {
      const hoverSubtle = t["bg-subtle"];
      const selected85 = mix(t["control-rgb"], surface, sel85Weight);
      const selected10 = mix(t["optic-rgb"], surface, sel10Weight);
      const upTint = mix(t["up-rgb"], surface, upAlpha);
      const downTint = mix(t["down-rgb"], surface, downAlpha);

      for (const [label, bg] of [
        ["panel", surface], ["hover-subtle", hoverSubtle],
        ["selected-8.5%", selected85], ["selected-10%", selected10],
      ] as const) {
        expect(contrast(t["ink-1"], bg), `${label} ink-1`).toBeGreaterThanOrEqual(4.5);
        expect(contrast(upInk, bg), `${label} up-ink`).toBeGreaterThanOrEqual(4.5);
        expect(contrast(downInk, bg), `${label} down-ink`).toBeGreaterThanOrEqual(4.5);
      }
      expect(contrast(upInk, upTint), "up-tint up-ink").toBeGreaterThanOrEqual(4.5);
      expect(contrast(downInk, downTint), "down-tint down-ink").toBeGreaterThanOrEqual(4.5);
    }
  });

  it("真实 --direction-tone 与独立 --down-rgb 守卫可捕获单边退化反例", () => {
    const paper = { ...themeTokens("midnight"), ...themeTokens("paper") };
    const rawTone = parseFloat(paper["direction-tone"]) / 100;
    expect(rawTone).toBeLessThan(1);
    expect(contrast(mix(paper.up, paper["ink-1"], rawTone), paper["bg-subtle"])).toBeGreaterThanOrEqual(4.5);
    expect(contrast(mix(paper.up, paper["ink-1"], 1.0), paper["bg-subtle"])).toBeLessThan(4.5);

    const chartDeskCss = readFileSync(resolve(src, "components/workstation/ChartDesk.module.css"), "utf8");
    const mutated = chartDeskCss.replace(/(--down-rgb\)\s*\/\s*)[\d.]+/, "$1.28");
    const upMatch = mutated.match(/\.price:global\(\.text-up\)\s+\.percent\s*\{[^}]*rgb\(var\(--up-rgb\)\s*\/\s*([\d.]+)\)/);
    const downMatch = mutated.match(/\.price:global\(\.text-down\)\s+\.percent\s*\{[^}]*rgb\(var\(--down-rgb\)\s*\/\s*([\d.]+)\)/);
    expect(Number(upMatch?.[1])).toBeCloseTo(0.08, 4);
    expect(Number(downMatch?.[1])).toBeCloseTo(0.28, 4);
    const daylightGreen = {
      ...themeTokens("midnight"),
      ...themeTokens("daylight"),
      ...declarations('[data-optic="daylight"][data-color-scheme="green-up"]'),
    };
    const downInk = mix(daylightGreen.down, daylightGreen["ink-1"], parseFloat(daylightGreen["direction-tone"] || "100%") / 100);
    const panel88 = mix(daylightGreen["bg-panel"], daylightGreen["bg-app"], 0.88);
    expect(contrast(downInk, mix(daylightGreen["down-rgb"], daylightGreen["bg-panel"], Number(downMatch![1])))).toBeLessThan(4.5);
    expect(contrast(downInk, mix(daylightGreen["down-rgb"], panel88, Number(downMatch![1])))).toBeLessThan(4.5);
  });
});
