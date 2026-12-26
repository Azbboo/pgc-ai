/**
 * Reusable headless Chrome CDP assertion helpers for PGC-AI Phase U1-U4 E2E.
 */

import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const DEFAULT_FORBIDDEN_FIXTURE = path.resolve(__dirname, "../fixtures/forbidden_terms.json");

const FALLBACK_FORBIDDEN = {
  global_main_ui: [
    "DuckDB",
    "Redis",
    "JWT",
    "API",
    "JSON",
    "WebSocket",
    "Polygon",
    "Massive",
    "OPRA",
    "工程",
  ],
  cn_a_extra: [
    "VWAP",
    "VBP",
    "SOP",
    "Rolling 20D",
    "LIVE",
    "IGNITE",
    "BLEED",
    "LAGGARD",
    "Stage 3",
    "SLOT",
    "D3",
    "Treemap",
    "MeoZ",
  ],
};

function loadForbiddenLists() {
  try {
    if (fs.existsSync(DEFAULT_FORBIDDEN_FIXTURE)) {
      const raw = JSON.parse(fs.readFileSync(DEFAULT_FORBIDDEN_FIXTURE, "utf8"));
      return {
        global_main_ui: raw.global_main_ui ?? raw.global ?? FALLBACK_FORBIDDEN.global_main_ui,
        cn_a_extra: raw.cn_a_extra ?? raw.cn_a ?? FALLBACK_FORBIDDEN.cn_a_extra,
      };
    }
  } catch {
    // Fall back to canonical AGENTS.md list
  }
  return FALLBACK_FORBIDDEN;
}

export async function checkViewportOverflow(
  session,
  viewports = [
    { width: 1440, height: 900 },
    { width: 1280, height: 720 },
  ],
  contextLabel = "page"
) {
  const results = [];
  for (const vp of viewports) {
    await session.setViewport(vp.width, vp.height);
    const metrics = await session.evalJs(`(() => ({
      innerWidth: window.innerWidth,
      innerHeight: window.innerHeight,
      scrollWidth: document.documentElement.scrollWidth,
      scrollHeight: document.documentElement.scrollHeight,
      url: window.location.pathname
    }))()`);

    if (metrics.scrollWidth > metrics.innerWidth) {
      throw new Error(
        `[${contextLabel}] Horizontal overflow at ${vp.width}x${vp.height} (${metrics.url}): scrollWidth=${metrics.scrollWidth} > innerWidth=${metrics.innerWidth}`
      );
    }
    if (metrics.scrollHeight > metrics.innerHeight) {
      throw new Error(
        `[${contextLabel}] Vertical overflow on locked screen at ${vp.width}x${vp.height} (${metrics.url}): scrollHeight=${metrics.scrollHeight} > innerHeight=${metrics.innerHeight}`
      );
    }
    results.push({ ...vp, ...metrics });
  }
  await session.setViewport(1440, 900);
  return results;
}

export async function checkNoNaNOrUndefined(session, contextLabel = "page") {
  const report = await session.evalJs(`(() => {
    const text = document.body ? (document.body.innerText || "") : "";
    const patterns = [
      { label: "NaN", re: /\\bNaN\\b/g },
      { label: "undefined", re: /\\bundefined\\b/g },
      { label: "Infinity", re: /\\bInfinity\\b/g },
      { label: "[object Object]", re: /\\[object Object\\]/g }
    ];
    const textHits = [];
    for (const p of patterns) {
      const m = text.match(p.re);
      if (m && m.length > 0) {
        const idx = text.search(p.re);
        const snippet = text.slice(Math.max(0, idx - 30), idx + 50).replace(/\\s+/g, " ");
        textHits.push({ label: p.label, count: m.length, snippet });
      }
    }

    const svgHits = [];
    for (const svg of document.querySelectorAll("svg")) {
      for (const node of svg.querySelectorAll("*")) {
        for (const attr of ["x", "y", "width", "height", "cx", "cy", "r", "x1", "y1", "x2", "y2", "d", "transform"]) {
          const val = node.getAttribute(attr);
          if (val && /\\bNaN\\b|\\bundefined\\b|\\bInfinity\\b/.test(val)) {
            svgHits.push({ tag: node.tagName, attr, val: val.slice(0, 80) });
          }
        }
      }
    }
    return { textHits, svgHits, url: window.location.pathname };
  })()`);

  if (report.textHits.length > 0 || report.svgHits.length > 0) {
    throw new Error(
      `[${contextLabel}] Found NaN/undefined/Infinity/[object Object] at ${report.url}: ${JSON.stringify(report)}`
    );
  }
  return report;
}

export async function checkForbiddenTerms(session, scope = "us", contextLabel = "page") {
  const lists = loadForbiddenLists();
  const terms =
    scope === "cn_a"
      ? [...lists.global_main_ui, ...lists.cn_a_extra]
      : [...lists.global_main_ui];

  const hits = await session.evalJs(`(() => {
    const text = document.body ? (document.body.innerText || "") : "";
    const terms = ${JSON.stringify(terms)};
    const found = [];
    for (const term of terms) {
      const isAscii = /^[A-Za-z0-9 _.-]+$/.test(term);
      let matched = false;
      let idx = -1;
      if (isAscii) {
        const escaped = term.replace(/[.*+?^$\\{\\}()|[\\]\\\\]/g, "\\\\$&").replace(/\\s+/g, "\\\\s+");
        const re = new RegExp("\\\\b" + escaped + "\\\\b", "i");
        idx = text.search(re);
        matched = idx !== -1;
      } else {
        // Do not flag exact financial sector names as developer copy.
        const content = term === "工程" ? text.replace(/建筑工程|工程机械|工程建设|工程咨询|工程服务/g, "    ") : text;
        idx = content.indexOf(term);
        matched = idx !== -1;
      }
      if (matched) {
        const snippet = text.slice(Math.max(0, idx - 25), idx + 45).replace(/\\s+/g, " ");
        found.push({ term, snippet });
      }
    }
    return found;
  })()`);

  if (hits.length > 0) {
    throw new Error(
      `[${contextLabel}] Forbidden terminology leaked (scope=${scope}): ${JSON.stringify(hits)}`
    );
  }
  return { scope, checkedCount: terms.length, hits: [] };
}

function parseRgbString(str) {
  if (!str) return null;
  const s = str.trim();
  const hex = s.match(/^#([0-9a-fA-F]{6})$/);
  if (hex) {
    const v = parseInt(hex[1], 16);
    return { r: (v >> 16) & 255, g: (v >> 8) & 255, b: v & 255 };
  }
  const rgb = s.match(/rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)/);
  if (rgb) {
    return { r: Number(rgb[1]), g: Number(rgb[2]), b: Number(rgb[3]) };
  }
  const spaceNums = s.match(/^(\d+)\s+(\d+)\s+(\d+)$/);
  if (spaceNums) {
    return { r: Number(spaceNums[1]), g: Number(spaceNums[2]), b: Number(spaceNums[3]) };
  }
  return null;
}

function rgbMatches(a, b, tol = 28) {
  if (!a || !b) return false;
  return (
    Math.abs(a.r - b.r) <= tol &&
    Math.abs(a.g - b.g) <= tol &&
    Math.abs(a.b - b.b) <= tol
  );
}

export async function checkColorScheme(session, expectedScheme = "red-up", contextLabel = "theme") {
  const state = await session.evalJs(`(() => {
    const root = document.documentElement;
    const cs = getComputedStyle(root);
    const datasetScheme = root.dataset.colorScheme || "";
    const up = cs.getPropertyValue("--up").trim();
    const down = cs.getPropertyValue("--down").trim();
    const upRgb = cs.getPropertyValue("--up-rgb").trim();
    const downRgb = cs.getPropertyValue("--down-rgb").trim();
    const svgFills = Array.from(document.querySelectorAll("svg rect, svg path"))
      .slice(0, 80)
      .map((el) => getComputedStyle(el).fill || el.getAttribute("fill") || "")
      .filter((v) => v && v !== "none" && v !== "transparent");
    const chartSvgs = Array.from(document.querySelectorAll("svg")).filter((s) => {
      const r = s.getBoundingClientRect();
      return r.width >= 120 && r.height >= 60;
    });
    const chartRectFills = chartSvgs
      .flatMap((s) => Array.from(s.querySelectorAll("rect")))
      .slice(0, 80)
      .map((el) => getComputedStyle(el).fill || el.getAttribute("fill") || "")
      .filter((v) => v && v !== "none" && v !== "transparent");
    const canvasCount = document.querySelectorAll("canvas").length;
    return {
      scheme: datasetScheme,
      datasetScheme,
      optic: root.dataset.optic || "",
      up,
      down,
      upRgb,
      downRgb,
      svgFills,
      chartSvgCount: chartSvgs.length,
      chartRectFills,
      canvasCount,
    };
  })()`);

  if (state.datasetScheme !== expectedScheme) {
    throw new Error(
      `[${contextLabel}] Expected document.documentElement.dataset.colorScheme="${expectedScheme}", got "${state.datasetScheme}"`
    );
  }

  const upColor = parseRgbString(state.up) || parseRgbString(state.upRgb);
  const downColor = parseRgbString(state.down) || parseRgbString(state.downRgb);
  if (!upColor || !downColor) {
    throw new Error(`[${contextLabel}] Unable to parse --up/--down CSS tokens: ${JSON.stringify(state)}`);
  }

  if (expectedScheme === "red-up") {
    if (!(upColor.r > upColor.g && downColor.g > downColor.r)) {
      throw new Error(
        `[${contextLabel}] Expected red-up (--up red, --down green), got up=${JSON.stringify(upColor)}, down=${JSON.stringify(downColor)}`
      );
    }
  } else if (expectedScheme === "green-up") {
    if (!(upColor.g > upColor.r && downColor.r > downColor.g)) {
      throw new Error(
        `[${contextLabel}] Expected green-up (--up green, --down red), got up=${JSON.stringify(upColor)}, down=${JSON.stringify(downColor)}`
      );
    }
  }

  const parsedSvgFills = state.svgFills.map(parseRgbString).filter(Boolean);
  const svgUpMatches = parsedSvgFills.filter((c) => rgbMatches(c, upColor)).length;
  const svgDownMatches = parsedSvgFills.filter((c) => rgbMatches(c, downColor)).length;

  const parsedChartRects = state.chartRectFills.map(parseRgbString).filter(Boolean);
  const chartUpMatches = parsedChartRects.filter((c) => rgbMatches(c, upColor)).length;
  const chartDownMatches = parsedChartRects.filter((c) => rgbMatches(c, downColor)).length;
  const coloredChartRects = parsedChartRects.filter((c) => {
    const spread = Math.max(c.r, c.g, c.b) - Math.min(c.r, c.g, c.b);
    const isBrokenBlack = c.r === 0 && c.g === 0 && c.b === 0;
    return spread >= 30 || isBrokenBlack;
  });
  if (
    state.chartSvgCount > 0 &&
    coloredChartRects.length > 0 &&
    chartUpMatches === 0 &&
    chartDownMatches === 0
  ) {
    throw new Error(
      `[${contextLabel}] Chart SVG fills do not reflect ${expectedScheme} --up/--down colors: fills=${JSON.stringify(state.chartRectFills.slice(0, 12))}`
    );
  }

  return {
    ...state,
    svgUpMatches,
    svgDownMatches,
    chartUpMatches,
    chartDownMatches,
  };
}

function normalizeWsChannel(rawUrl) {
  const value = String(rawUrl || "");
  try {
    return new URL(value, "http://localhost").pathname.replace(/\/+$/, "") || "/";
  } catch {
    return value.split(/[?#]/)[0].replace(/\/+$/, "") || "/";
  }
}

export function auditOpenWebSockets(
  openWs,
  { maxOpenWs = 2, maxPerChannel = 1, forbidUsWs = false, contextLabel = "leaks" } = {}
) {
  const byChannel = {};
  for (const ws of openWs) {
    const channel = normalizeWsChannel(ws?.url);
    byChannel[channel] = (byChannel[channel] || 0) + 1;
  }
  const duplicated = Object.entries(byChannel).filter(([, count]) => count > maxPerChannel);
  if (duplicated.length > 0) {
    throw new Error(
      `[${contextLabel}] Duplicate WebSocket channel connections (maxPerChannel=${maxPerChannel}): ${JSON.stringify({ byChannel, openWs })}`
    );
  }
  if (maxOpenWs !== null && openWs.length > maxOpenWs) {
    throw new Error(
      `[${contextLabel}] Too many open WebSockets (${openWs.length} > ${maxOpenWs}): ${JSON.stringify({ byChannel, openWs })}`
    );
  }
  if (forbidUsWs) {
    const usSockets = openWs.filter((w) => String(w?.url || "").includes("/ws/us/options"));
    if (usSockets.length > 0) {
      throw new Error(
        `[${contextLabel}] Zombie /ws/us/options WebSocket still open after leaving US view: ${JSON.stringify(usSockets)}`
      );
    }
  }
  return { openWsCount: openWs.length, byChannel };
}

export async function checkNoLeaks(
  session,
  { maxOpenWs = 2, maxPerChannel = 1, forbidUsWs = false, maxActiveResizeObservers = null, contextLabel = "leaks" } = {}
) {
  if (session.consoleErrors.length > 0) {
    throw new Error(
      `[${contextLabel}] Console errors detected: ${JSON.stringify(session.consoleErrors)}`
    );
  }
  if (session.pageErrors.length > 0) {
    throw new Error(
      `[${contextLabel}] Uncaught page errors detected: ${JSON.stringify(session.pageErrors)}`
    );
  }

  const openWs = session.getOpenWebSockets({ ignoreHmr: true });
  const wsAudit = auditOpenWebSockets(openWs, { maxOpenWs, maxPerChannel, forbidUsWs, contextLabel });

  const roStats = await session.getResizeObserverStats();
  if (
    maxActiveResizeObservers !== null &&
    roStats &&
    roStats.activeObserved > maxActiveResizeObservers
  ) {
    throw new Error(
      `[${contextLabel}] ResizeObserver leak suspected: activeObserved=${roStats.activeObserved} > ${maxActiveResizeObservers} (${JSON.stringify(roStats)})`
    );
  }

  const nativeDialogs = await session.getNativeDialogCalls();
  if (nativeDialogs.length > 0) {
    throw new Error(
      `[${contextLabel}] Forbidden native browser dialog invoked (alert/confirm/prompt): ${JSON.stringify(nativeDialogs)}`
    );
  }

  return { openWsCount: wsAudit.openWsCount, byChannel: wsAudit.byChannel, roStats };
}
