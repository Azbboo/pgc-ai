#!/usr/bin/env node
/**
 * Headless Chrome CDP E2E runner for PGC-AI Phase U1-U4.
 * Usage:
 *   node tests/e2e/browser/run_browser_e2e.mjs --web-url http://127.0.0.1:13000 --api-url http://127.0.0.1:18000 [--scenario ALL|<name>] [--json-out report.json]
 */

import { scenarioUsLabAndLedger } from "./scenario_ledger.mjs";
import fs from "node:fs";
import path from "node:path";
import { setTimeout as delay } from "node:timers/promises";
import { launchHeadlessChrome } from "./cdp_client.mjs";
import {
  checkColorScheme,
  checkForbiddenTerms,
  checkNoLeaks,
  checkNoNaNOrUndefined,
  checkViewportOverflow,
} from "./checks.mjs";

function parseArgs(argv) {
  const args = {
    webUrl: process.env.PGC_E2E_WEB_URL || "http://127.0.0.1:13000",
    apiUrl: process.env.PGC_E2E_API_URL || "http://127.0.0.1:18000",
    scenario: "ALL",
    jsonOut: "",
  };
  for (let i = 2; i < argv.length; i += 1) {
    const flag = argv[i];
    if (flag === "--web-url" && argv[i + 1]) {
      args.webUrl = argv[++i].replace(/\/$/, "");
    } else if (flag === "--api-url" && argv[i + 1]) {
      args.apiUrl = argv[++i].replace(/\/$/, "");
    } else if (flag === "--scenario" && argv[i + 1]) {
      args.scenario = argv[++i];
    } else if (flag === "--json-out" && argv[i + 1]) {
      args.jsonOut = argv[++i];
    } else if (flag === "--help" || flag === "-h") {
      args.help = true;
    }
  }
  return args;
}

async function scenarioUsOptionsDesk(session, { webUrl }) {
  session.clearErrors();
  await session.navigate(`${webUrl}/us/options`, 1400);

  await session.waitFor(
    `(document.body.innerText || "").includes("NVDA") && (document.body.innerText || "").includes("SPY")`,
    12000
  );

  // Verify 3-pane layout + K-line Canvas + D3 GEX SVG rendered with non-zero size
  const mediaCheck = await session.evalJs(`(() => {
    const canvases = Array.from(document.querySelectorAll("canvas")).map((c) => {
      const r = c.getBoundingClientRect();
      return { width: r.width, height: r.height };
    });
    const svgs = Array.from(document.querySelectorAll("svg")).map((s) => {
      const r = s.getBoundingClientRect();
      return { width: r.width, height: r.height, children: s.children.length };
    });
    const hasChartCanvas = canvases.some((c) => c.width >= 200 && c.height >= 120);
    const hasD3GexSvg = svgs.some((s) => s.width >= 120 && s.height >= 60 && s.children > 0);
    return { canvasesCount: canvases.length, hasChartCanvas, hasD3GexSvg };
  })()`);

  if (!mediaCheck.hasChartCanvas) {
    throw new Error(`Expected non-zero lightweight-charts K-line canvas on /us/options: ${JSON.stringify(mediaCheck)}`);
  }
  if (!mediaCheck.hasD3GexSvg) {
    throw new Error(`Expected non-zero D3 GEX SVG on /us/options: ${JSON.stringify(mediaCheck)}`);
  }

  // Switch from one real chain to the next, retaining neither the old symbol nor the old expiry.
  for (const symbol of ["SPY", "NVDA"]) {
    await session.clickByText("main aside button[aria-pressed]", symbol);
    await session.waitFor(`document.querySelector('button[aria-label^="O:${symbol}"][aria-label*=" Bid"]') !== null`);
  }
  const expClicked = await session.evalJs(`(() => {
    const target = document.querySelector('[aria-label="选择到期日"] button[aria-pressed="false"]');
    if (!target) return null;
    const date = target.innerText.slice(0, 10);
    target.click();
    return date;
  })()`);
  if (!expClicked) throw new Error("Expected a second listed expiry in the isolated chain");
  const prefix = "O:NVDA" + expClicked.slice(2).replaceAll("-", "");
  await session.waitFor(`document.querySelector('button[aria-label^="${prefix}"][aria-label*=" Bid"]') !== null`);
  const translated = await session.evalJs(`["GEX", "0DTE", "Delta", "IV"].every(term =>
    [...document.querySelectorAll("main [title]")].some(n =>
      n.innerText.trim() === term && /[一-龥]/.test(n.title)))`);
  if (!translated) throw new Error("Expected Chinese explanations for option trading terms");
  await session.waitFor(`document.querySelector('svg[aria-label*="GEX"] [role="button"]') !== null`);
  await session.clickBySelector('svg[aria-label*="GEX"] [role="button"]');
  await session.waitFor(`document.querySelector('main tr[data-located=true]') !== null`);
  await session.clickBySelector('button[aria-label^="取消定位行权价"]');
  await session.waitFor(`!document.querySelector('main tr[data-located=true]')`);

  await checkViewportOverflow(session, undefined, "us_options_desk");
  await checkNoNaNOrUndefined(session, "us_options_desk");
  await checkForbiddenTerms(session, "us", "us_options_desk");
  await checkNoLeaks(session, { maxOpenWs: 1, contextLabel: "us_options_desk" });

  return { expClicked, mediaCheck };
}

async function scenarioUsFlowRadar(session, { webUrl }) {
  session.clearErrors();
  await session.navigate(`${webUrl}/us/flow`, 1300);

  await session.waitFor(
    `(() => {
      const main = document.querySelector("main") || document.body;
      const txt = main.innerText || "";
      const hasControls = main.querySelectorAll('input, button[aria-haspopup="listbox"]').length >= 1;
      const hasTableOrFeed =
        main.querySelectorAll("table, [role='table'], [role='grid'], [data-flow-row]").length >= 1 ||
        /暂无|没有|无异动|未发现|未捕获/.test(txt);
      return txt.length > 40 && hasControls && hasTableOrFeed;
    })()`,
    10000
  );

  // Check the status on the radar itself, including a genuine unavailable state.
  const flowMeta = await session.evalJs(`(() => {
    const main = document.querySelector("main") || document.body;
    const mainTxt = main.innerText || "";
    const hasDelayOrLiveBadge =
      /异动行情待补|延迟|快照增量|实时/.test(mainTxt);
    const filterControlsCount = main.querySelectorAll('input, button[aria-haspopup="listbox"]').length;
    const rowCount = main.querySelectorAll("tbody tr, [role='row'], [data-flow-row]").length;
    const hasTableHeader = main.querySelectorAll("table thead th, [role='columnheader']").length >= 2;
    const hasChineseEmptyState = /暂无|没有|无异动|未发现|未捕获/.test(mainTxt);
    return {
      hasDelayOrLiveBadge,
      filterControlsCount,
      rowCount,
      hasTableHeader,
      hasChineseEmptyState,
    };
  })()`);

  if (!flowMeta.hasDelayOrLiveBadge) {
    throw new Error("Expected transparent delayed/live data indicator on /us/flow");
  }
  if (flowMeta.filterControlsCount < 1) {
    throw new Error(`Expected filter controls inside /us/flow main workspace: ${JSON.stringify(flowMeta)}`);
  }
  if (flowMeta.rowCount < 1 && !flowMeta.hasTableHeader && !flowMeta.hasChineseEmptyState) {
    throw new Error(`Expected flow table/rows or explicit Chinese empty state on /us/flow: ${JSON.stringify(flowMeta)}`);
  }

  const filter = `document.querySelector('button[aria-haspopup="listbox"][aria-label="标的筛选"]')`;
  await session.waitFor(`${filter}?.disabled === false`);
  await session.evalJs(`${filter}.click()`);
  const nvda = `document.getElementById(${filter}.getAttribute("aria-controls"))
    ?.querySelector('[role="option"][data-value="NVDA"]')`;
  await session.waitFor(`Boolean(${nvda})`);
  await session.evalJs(`${nvda}.click()`);
  await session.waitFor(`${filter}.dataset.selectValue === "NVDA"`);

  await checkViewportOverflow(session, undefined, "us_flow_radar");
  await checkNoNaNOrUndefined(session, "us_flow_radar");
  await checkForbiddenTerms(session, "us", "us_flow_radar");
  await checkNoLeaks(session, { maxOpenWs: 1, contextLabel: "us_flow_radar" });

  return flowMeta;
}

async function scenarioMarketSwitchAndAShareRegression(session, { webUrl }) {
  session.clearErrors();

  // 1. Verify all 5 A-share views render cleanly without overflow or forbidden terms
  for (const route of ["/", "/screener", "/theme", "/echelon", "/review"]) {
    await session.navigate(`${webUrl}${route}`, 900);
    await session.waitFor(`(document.body.innerText || "").trim().length > 40`, 8000);
    await checkViewportOverflow(session, undefined, `ashare_${route}`);
    await checkNoNaNOrUndefined(session, `ashare_${route}`);
    await checkForbiddenTerms(session, "cn_a", `ashare_${route}`);
  }

  // 2. On '/', test ⌘K finds A-share stock 600519
  await session.navigate(`${webUrl}/`, 1000);
  await session.waitFor(`document.documentElement.dataset.terminalReady === "1"`, 15000);
  await session.clickBySelector('header button[aria-label="搜索股票或功能"]');
  await session.waitFor(`document.querySelector('[role="dialog"] input') !== null`, 15000);
  await delay(150);
  await session.typeIntoSelector('[role="dialog"] input', "600519");
  try {
    await session.waitFor(
      `(document.querySelector('[role="dialog"]')?.innerText || "").includes("600519")`,
      12000
    );
  } catch (err) {
    const diag = await session.evalJs(`(() => {
      const dlg = document.querySelector('[role="dialog"]');
      const inp = dlg ? dlg.querySelector('input') : null;
      return {
        hasDialog: Boolean(dlg),
        inputValue: inp ? inp.value : null,
        dialogText: dlg ? (dlg.innerText || "").slice(0, 300) : null,
      };
    })()`);
    throw new Error(
      `${err instanceof Error ? err.message : String(err)} | diag=${JSON.stringify({ ...diag, consoleErrors: session.consoleErrors.slice(0, 5) })}`
    );
  }
  await session.dispatchShortcut("Escape");
  await delay(200);

  // Check the full strip, including secondary indices on larger displays.
  await session.setViewport(1620, 940);
  await session.clickByText("header button", "美股");
  await session.waitFor(`window.location.pathname.startsWith("/us")`, 15000);
  await session.waitFor(
    `["SPY", "QQQ", "IWM", "VIX"].every((s) => (document.querySelector("header")?.innerText || "").includes(s))`,
    15000
  );

  // 4. Open ⌘K in US mode -> finds NVDA, must NOT leak A-share 600519
  await session.evalJs(`(() => {
    const btn = Array.from(document.querySelectorAll("header button")).find((b) =>
      (b.innerText || "").includes("⌘K") || (b.title || "").includes("⌘K")
    );
    if (btn) btn.click();
  })()`);
  await session.waitFor(`document.querySelector('[role="dialog"] input') !== null`, 15000);
  await delay(150);
  await session.typeIntoSelector('[role="dialog"] input', "NVDA");
  await session.waitFor(
    `(document.querySelector('[role="dialog"]')?.innerText || "").includes("NVDA")`,
    12000
  );
  await session.typeIntoSelector('[role="dialog"] input', "600519");
  await delay(500);
  const leakedAshareInUs = await session.evalJs(
    `(document.querySelector('[role="dialog"]')?.innerText || "").includes("贵州茅台")`
  );
  if (leakedAshareInUs) {
    throw new Error("A-share symbol 贵州茅台 leaked into US Command Palette scope!");
  }
  await session.dispatchShortcut("Escape");

  // 5. Switch back to "A股" -> verify '/' restores cleanly & zero zombie /ws/us/options
  await session.clickByText("header button", "A股");
  await session.waitFor(`window.location.pathname === "/"`, 10000);
  await delay(700);

  await checkNoLeaks(session, {
    maxOpenWs: 1,
    forbidUsWs: true,
    contextLabel: "market_switch_back_to_cn_a",
  });

  return { ok: true };
}

async function scenarioColorToggleAndTerminology(session, { webUrl }) {
  session.clearErrors();
  await session.navigate(`${webUrl}/us/options`, 1300);
  await session.waitFor(`document.documentElement.dataset.terminalReady === "1"`, 15000);

  // Verify default red-up scheme
  const initialColor = await checkColorScheme(session, "red-up", "default_red_up");

  // Open SettingsModal via avatar menu in TopWorkstationBar
  await session.evalJs(`(() => {
    const btns = Array.from(document.querySelectorAll("header button"));
    const menuTriggers = btns.filter((b) => (b.innerText || "").includes("登录") || (b.innerText || "").includes("E2E") || (b.innerText || "").includes("trader"));
    (menuTriggers[0] || btns[btns.length - 1]).click();
  })()`);
  await session.waitFor(
    `Array.from(document.querySelectorAll("button")).some((b) => (b.innerText || "").includes("设置"))`,
    8000
  );
  await session.clickByText("button", "设置");
  await session.waitFor(`document.querySelector('[role="dialog"]') !== null`, 15000);

  // Toggle color scheme to green-up
  await session.clickByText('[role="dialog"] button', "绿涨红跌");
  await delay(400);
  const toggledColor = await checkColorScheme(session, "green-up", "toggled_green_up");

  // Close SettingsModal before main-UI forbidden word checks
  await session.dispatchShortcut("Escape");
  await delay(250);

  // Verify green-up persists across route transitions and check terminology & overflow
  for (const step of [
    { path: "/us/flow", scope: "us" },
    { path: "/us/lab", scope: "us" },
    { path: "/", scope: "cn_a" },
    { path: "/us/options", scope: "us" },
  ]) {
    await session.navigate(`${webUrl}${step.path}`, 1000);
    await session.waitFor(`document.documentElement.dataset.terminalReady === "1"`, 15000);
    await checkColorScheme(session, "green-up", `persisted_${step.path}`);
    await checkNoNaNOrUndefined(session, `traverse_${step.path}`);
    await checkForbiddenTerms(session, step.scope, `traverse_${step.path}`);
    await checkViewportOverflow(session, [{ width: 1440, height: 900 }], `traverse_${step.path}`);
  }

  // Restore red-up on /us/options before testing SPA unmount cleanup
  await session.evalJs(`(() => {
    const btns = Array.from(document.querySelectorAll("header button"));
    const trigger = btns.find((b) => (b.innerText || "").includes("登录") || (b.innerText || "").includes("E2E") || (b.innerText || "").includes("trader")) || btns[btns.length - 1];
    trigger.click();
  })()`);
  await session.waitFor(
    `Array.from(document.querySelectorAll("button")).some((b) => (b.innerText || "").includes("设置"))`,
    8000
  );
  await session.clickByText("button", "设置");
  await session.waitFor(`document.querySelector('[role="dialog"]') !== null`, 15000);
  await session.clickByText('[role="dialog"] button', "红涨绿跌");
  await session.dispatchShortcut("Escape");
  await delay(300);

  // Capture ResizeObserver baseline on /us/options right before SPA market switch
  const baselineRo = await session.getResizeObserverStats();

  // Switch to A-share '/' via SPA click on the "A股" capsule (never full-page reload!)
  await session.clickByText("header button", "A股");
  await session.waitFor(`window.location.pathname === "/"`, 10000);
  await delay(800);

  await checkNoNaNOrUndefined(session, "spa_switch_cn_a");
  await checkForbiddenTerms(session, "cn_a", "spa_switch_cn_a");
  await checkViewportOverflow(session, [{ width: 1440, height: 900 }], "spa_switch_cn_a");

  const finalRo = await session.getResizeObserverStats();
  if (baselineRo.activeObserved > 0 && finalRo.disconnected <= baselineRo.disconnected) {
    throw new Error(
      `Expected ResizeObserver disconnect() calls when unmounting /us/options via SPA switch: baseline=${JSON.stringify(baselineRo)}, final=${JSON.stringify(finalRo)}`
    );
  }

  await checkNoLeaks(session, {
    maxOpenWs: 1,
    forbidUsWs: true,
    maxActiveResizeObservers: Math.max(2, baselineRo.activeObserved),
    contextLabel: "color_toggle_and_terminology_final",
  });

  return { initialColor, toggledColor, baselineRo, finalRo };
}

const SCENARIOS = {
  us_options_desk: scenarioUsOptionsDesk,
  us_flow_radar: scenarioUsFlowRadar,
  us_lab_and_ledger: scenarioUsLabAndLedger,
  market_switch_and_ashare_regression: scenarioMarketSwitchAndAShareRegression,
  color_toggle_and_terminology: scenarioColorToggleAndTerminology,
};

async function main() {
  const args = parseArgs(process.argv);
  if (args.help) {
    console.log(
      `Usage: node tests/e2e/browser/run_browser_e2e.mjs [--web-url URL] [--api-url URL] [--scenario ALL|${Object.keys(SCENARIOS).join("|")}] [--json-out FILE]`
    );
    process.exit(0);
  }
  const selectedNames =
    args.scenario === "ALL" ? Object.keys(SCENARIOS) : [args.scenario];

  for (const name of selectedNames) {
    if (!SCENARIOS[name]) {
      console.error(`Unknown scenario "${name}". Available: ${Object.keys(SCENARIOS).join(", ")}`);
      process.exit(2);
    }
  }

  const results = [];
  let failed = 0;

  for (const name of selectedNames) {
    const session = await launchHeadlessChrome({ width: 1440, height: 900 });
    const startedAt = Date.now();
    try {
      const detail = await SCENARIOS[name](session, {
        webUrl: args.webUrl,
        apiUrl: args.apiUrl,
      });
      results.push({
        scenario: name,
        status: "passed",
        durationMs: Date.now() - startedAt,
        detail,
      });
    } catch (err) {
      failed += 1;
      results.push({
        scenario: name,
        status: "failed",
        durationMs: Date.now() - startedAt,
        error: err instanceof Error ? err.message : String(err),
      });
    } finally {
      await session.close();
    }
  }

  const summary = {
    webUrl: args.webUrl,
    apiUrl: args.apiUrl,
    total: results.length,
    passed: results.length - failed,
    failed,
    results,
  };

  if (args.jsonOut) {
    fs.mkdirSync(path.dirname(path.resolve(args.jsonOut)), { recursive: true });
    fs.writeFileSync(args.jsonOut, JSON.stringify(summary, null, 2), "utf8");
  }

  console.log(JSON.stringify(summary, null, 2));
  process.exit(failed > 0 ? 1 : 0);
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
