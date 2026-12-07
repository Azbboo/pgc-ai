/**
 * Reusable headless Chrome CDP assertion helpers for PGC-AI ADR-003 E2E.
 */

import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const FORBIDDEN_FIXTURE = path.resolve(__dirname, "../fixtures/forbidden_terms.json");

function loadForbiddenLists() {
  const raw = JSON.parse(fs.readFileSync(FORBIDDEN_FIXTURE, "utf8"));
  return {
    global: raw.global ?? [],
    cn_a: raw.cn_a ?? [],
  };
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
        textHits.push({
          label: p.label,
          count: m.length,
          snippet: text.slice(Math.max(0, idx - 30), idx + 50).replace(/\\s+/g, " "),
        });
      }
    }
    return { textHits, url: window.location.pathname };
  })()`);

  if (report.textHits.length > 0) {
    throw new Error(`[${contextLabel}] Found sentinel tokens at ${report.url}: ${JSON.stringify(report)}`);
  }
  return report;
}

export async function checkForbiddenTerms(session, scope = "cn_a", contextLabel = "page") {
  const lists = loadForbiddenLists();
  const terms = scope === "cn_a" ? [...lists.global, ...lists.cn_a] : [...lists.global];

  const hits = await session.evalJs(`(() => {
    const text = document.body ? (document.body.innerText || "") : "";
    const terms = ${JSON.stringify(terms)};
    const found = [];
    for (const term of terms) {
      const isAscii = /^[A-Za-z0-9 _.-]+$/.test(term);
      let idx = -1;
      if (isAscii) {
        const escaped = term.replace(/[.*+?^$\\{\\}()|[\\]\\\\]/g, "\\\\$&").replace(/\\s+/g, "\\\\s+");
        idx = text.search(new RegExp("\\\\b" + escaped + "\\\\b", "i"));
      } else {
        idx = text.indexOf(term);
      }
      if (idx !== -1) {
        found.push({
          term,
          snippet: text.slice(Math.max(0, idx - 25), idx + 45).replace(/\\s+/g, " "),
        });
      }
    }
    return found;
  })()`);

  if (hits.length > 0) {
    throw new Error(`[${contextLabel}] Forbidden terminology leaked (scope=${scope}): ${JSON.stringify(hits)}`);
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
  if (rgb) return { r: Number(rgb[1]), g: Number(rgb[2]), b: Number(rgb[3]) };
  const spaceNums = s.match(/^(\d+)\s+(\d+)\s+(\d+)$/);
  if (spaceNums) return { r: Number(spaceNums[1]), g: Number(spaceNums[2]), b: Number(spaceNums[3]) };
  return null;
}

export async function checkColorScheme(session, expectedScheme = "red-up", contextLabel = "theme") {
  const state = await session.evalJs(`(() => {
    const root = document.documentElement;
    const cs = getComputedStyle(root);
    return {
      datasetScheme: root.dataset.colorScheme || "",
      up: cs.getPropertyValue("--up").trim(),
      down: cs.getPropertyValue("--down").trim(),
      upRgb: cs.getPropertyValue("--up-rgb").trim(),
      downRgb: cs.getPropertyValue("--down-rgb").trim(),
    };
  })()`);

  const upColor = parseRgbString(state.up) || parseRgbString(state.upRgb);
  const downColor = parseRgbString(state.down) || parseRgbString(state.downRgb);
  if (!upColor || !downColor) {
    throw new Error(`[${contextLabel}] Unable to parse --up/--down CSS vars: ${JSON.stringify(state)}`);
  }

  if (expectedScheme === "red-up") {
    if (!(upColor.r > upColor.g && downColor.g > downColor.r)) {
      throw new Error(`[${contextLabel}] Expected red-up CSS tokens, got ${JSON.stringify(state)}`);
    }
  } else if (expectedScheme === "green-up") {
    if (!(upColor.g > upColor.r && downColor.r > downColor.g)) {
      throw new Error(`[${contextLabel}] Expected green-up CSS tokens, got ${JSON.stringify(state)}`);
    }
  }
  return state;
}

export async function checkNoLeaks(session, { maxOpenWs = 1, forbidTradingWs = false, contextLabel = "leaks" } = {}) {
  if (session.consoleErrors.length > 0) {
    throw new Error(`[${contextLabel}] Console errors: ${JSON.stringify(session.consoleErrors)}`);
  }
  if (session.pageErrors.length > 0) {
    throw new Error(`[${contextLabel}] Page errors: ${JSON.stringify(session.pageErrors)}`);
  }
  const openWs = session.getOpenWebSockets({ ignoreHmr: true });
  if (openWs.length > maxOpenWs) {
    throw new Error(`[${contextLabel}] Too many open WebSockets (${openWs.length} > ${maxOpenWs}): ${JSON.stringify(openWs)}`);
  }
  if (forbidTradingWs) {
    const tradingWs = openWs.filter((w) => w.url.includes("/ws/v1/intraday-flash") || w.url.includes("/ws/us/options"));
    if (tradingWs.length > 0) {
      throw new Error(`[${contextLabel}] Unexpected trading WebSocket open: ${JSON.stringify(tradingWs)}`);
    }
  }
  const nativeDialogs = await session.getNativeDialogCalls();
  if (nativeDialogs.length > 0) {
    throw new Error(`[${contextLabel}] Native dialog invoked (alert/confirm/prompt): ${JSON.stringify(nativeDialogs)}`);
  }
  return { openWsCount: openWs.length };
}
