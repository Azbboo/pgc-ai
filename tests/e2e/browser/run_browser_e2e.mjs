#!/usr/bin/env node
/**
 * Headless Chrome CDP E2E runner for PGC-AI Phase U1-U4.
 * Usage:
 *   node tests/e2e/browser/run_browser_e2e.mjs --web-url http://127.0.0.1:13000 --api-url http://127.0.0.1:18000 [--scenario ALL|<name>] [--json-out report.json]
 */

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

async function registerAndLoginTrader(session, { webUrl, apiUrl }) {
  const uniq = `${Date.now()}_${Math.floor(Math.random() * 10000)}`;
  const username = `e2e_trader_${uniq}`;
  const password = `PgcE2e!${uniq}`;

  const regRes = await fetch(`${apiUrl}/api/v1/auth/register`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      username,
      password,
      display_name: "E2E期权交易员",
    }),
  });
  if (!regRes.ok) {
    throw new Error(`Failed to register ephemeral E2E trader: ${regRes.status} ${await regRes.text()}`);
  }

  await session.navigate(`${webUrl}/login`, 900);
  await session.waitFor(`document.querySelector('input') !== null`, 10000);

  const filled = await session.evalJs(`(() => {
    const inputs = Array.from(document.querySelectorAll("input"));
    const userInput =
      inputs.find((i) => i.name === "username" || (i.placeholder || "").includes("用户名") || i.type === "text") ||
      inputs[0];
    const passInput = inputs.find((i) => i.type === "password") || inputs[1];
    if (!userInput || !passInput) return false;
    const setVal = (el, val) => {
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set;
      if (setter) setter.call(el, val);
      else el.value = val;
      el.dispatchEvent(new Event("input", { bubbles: true }));
      el.dispatchEvent(new Event("change", { bubbles: true }));
    };
    setVal(userInput, ${JSON.stringify(username)});
    setVal(passInput, ${JSON.stringify(password)});
    const submitBtn =
      document.querySelector('form button[type="submit"]') ||
      Array.from(document.querySelectorAll("form button")).find((b) =>
        (b.innerText || "").includes("登录并进入工作台")
      );
    if (!submitBtn) return false;
    submitBtn.click();
    return true;
  })()`);

  if (!filled) {
    throw new Error("Unable to locate login form inputs/submit button on /login");
  }

  await session.waitFor(`!window.location.pathname.startsWith("/login")`, 12000);
  await delay(600);
  return { username, password };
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

  // Click NVDA in Elite Pool (deepest interactive element inside main, never outer wrapper div)
  const clickedInteractive = await session.evalJs(`(() => {
    const root = document.querySelector("main") || document.body;
    const interactive = Array.from(root.querySelectorAll("button, [role='button'], tr"))
      .filter((el) => {
        const r = el.getBoundingClientRect();
        return r.width > 0 && r.height > 0 && (el.innerText || el.textContent || "").includes("NVDA");
      });
    if (interactive.length === 0) return false;
    interactive.sort((a, b) => {
      const ra = a.getBoundingClientRect();
      const rb = b.getBoundingClientRect();
      return ra.width * ra.height - rb.width * rb.height;
    });
    interactive[0].scrollIntoView({ block: "center", inline: "center" });
    interactive[0].click();
    return true;
  })()`);
  if (!clickedInteractive) {
    await session.clickDeepestByText("main [data-symbol], main li, main div", "NVDA");
  }
  await delay(700);

  // Switch expiration tabs if 0DTE / 周 / 月 tabs are present
  const expClicked = await session.evalJs(`(() => {
    const btns = Array.from(document.querySelectorAll("button"));
    const target = btns.find((b) => /0DTE|周|月|\\d{4}-\\d{2}-\\d{2}/.test(b.innerText || ""));
    if (target) {
      target.click();
      return target.innerText.trim();
    }
    return null;
  })()`);
  if (expClicked) await delay(500);

  // Hover an option acronym tooltip (IVR / GEX / 0DTE) to verify Chinese tooltip support
  await session.evalJs(`(() => {
    const el = Array.from(document.querySelectorAll("span, abbr, button, th")).find((n) =>
      /^(IVR|GEX|0DTE|Delta|Gamma)$/.test((n.innerText || "").trim())
    );
    if (el) {
      el.dispatchEvent(new MouseEvent("mouseenter", { bubbles: true }));
      el.dispatchEvent(new MouseEvent("mouseover", { bubbles: true }));
    }
  })()`);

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
      const hasControls = main.querySelectorAll("input, select").length >= 1;
      const hasTableOrFeed =
        main.querySelectorAll("table, [role='table'], [role='grid'], [data-flow-row]").length >= 1 ||
        /暂无|没有|无异动|未发现|未捕获/.test(txt);
      return txt.length > 40 && hasControls && hasTableOrFeed;
    })()`,
    10000
  );

  // Check transparent Starter delay indicator or live OPRA label + discriminating /us/flow DOM elements
  const flowMeta = await session.evalJs(`(() => {
    const txt = document.body.innerText || "";
    const main = document.querySelector("main") || document.body;
    const mainTxt = main.innerText || "";
    const hasDelayOrLiveBadge =
      txt.includes("延迟") || txt.includes("快照增量") || txt.includes("实时");
    const filterControlsCount = main.querySelectorAll("input, select").length;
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

  // Trigger underlying filter if present
  await session.evalJs(`(() => {
    const select = document.querySelector("select");
    if (select) {
      const opt = Array.from(select.options).find((o) => o.value === "NVDA" || o.text.includes("NVDA"));
      if (opt) {
        select.value = opt.value;
        select.dispatchEvent(new Event("change", { bubbles: true }));
      }
    }
  })()`);
  await delay(500);

  await checkViewportOverflow(session, undefined, "us_flow_radar");
  await checkNoNaNOrUndefined(session, "us_flow_radar");
  await checkForbiddenTerms(session, "us", "us_flow_radar");
  await checkNoLeaks(session, { maxOpenWs: 1, contextLabel: "us_flow_radar" });

  return flowMeta;
}

async function scenarioUsLabAndLedger(session, { webUrl, apiUrl }) {
  session.clearErrors();
  const user = await registerAndLoginTrader(session, { webUrl, apiUrl });

  await session.navigate(`${webUrl}/us/options`, 1300);
  await session.waitFor(`(document.body.innerText || "").includes("NVDA")`, 10000);

  // Open AI Copilot tab in right pane if not already active
  await session.evalJs(`(() => {
    const btns = Array.from(document.querySelectorAll("button"));
    const tab = btns.find((b) => /AI|副驾驶|策略/.test(b.innerText || ""));
    if (tab) tab.click();
  })()`);
  await delay(300);

  // Enter strategy draft prompt and trigger OptionStrategyDraft generation
  const prompted = await session.evalJs(`(() => {
    const input =
      document.querySelector("textarea") ||
      Array.from(document.querySelectorAll("input")).find((i) =>
        (i.placeholder || "").includes("策略") || (i.placeholder || "").includes("期权") || (i.placeholder || "").includes("问")
      );
    if (!input) return false;
    const proto = input.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(proto, "value")?.set;
    if (setter) setter.call(input, "NVDA 下周温和看涨到 155，单笔最大亏损不超过 500");
    else input.value = "NVDA 下周温和看涨到 155，单笔最大亏损不超过 500";
    input.dispatchEvent(new Event("input", { bubbles: true }));
    input.dispatchEvent(new Event("change", { bubbles: true }));
    const sendBtn =
      Array.from(document.querySelectorAll("button")).find(
        (b) => (b.innerText || "").trim() === "生成策略草案"
      ) ||
      Array.from(document.querySelectorAll("button")).find((b) =>
        /生成策略草案/.test((b.innerText || "").trim())
      );
    if (!sendBtn) return false;
    sendBtn.click();
    return true;
  })()`);

  if (!prompted) {
    throw new Error("Could not find AI Copilot draft prompt input/button on /us/options");
  }

  // Wait for "载入盈亏沙盘" button to appear and click it
  await session.waitFor(
    `Array.from(document.querySelectorAll("button")).some((b) => (b.innerText || "").includes("载入盈亏沙盘"))`,
    15000
  );
  await session.clickByText("button", "载入盈亏沙盘");
  await session.waitFor(`window.location.pathname.startsWith("/us/lab")`, 10000);
  await delay(1000);

  // Verify chart.js canvas and scenario sliders on /us/lab
  const labInfo = await session.evalJs(`(() => {
    const canvases = document.querySelectorAll("canvas").length;
    const sliders = Array.from(document.querySelectorAll('input[type="range"]'));
    let changedCount = 0;
    if (sliders.length > 0) {
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set;
      for (const s of sliders) {
        const min = s.min !== "" ? Number(s.min) : -20;
        const max = s.max !== "" ? Number(s.max) : 20;
        const cur = Number(s.value || 0);
        const step = s.step && s.step !== "any" ? Number(s.step) : 1;
        const span = Math.max(step, max - min);
        const rawDelta = Math.max(step, Math.round((span * 0.2) / step) * step);
        const nextNum = cur <= min + 1e-9
          ? Math.min(max, cur + rawDelta)
          : Math.max(min, cur - rawDelta);
        const nextVal = String(nextNum);
        if (setter) setter.call(s, nextVal);
        else s.value = nextVal;
        s.dispatchEvent(new Event("input", { bubbles: true }));
        s.dispatchEvent(new Event("change", { bubbles: true }));
        if (Number(s.value) !== cur) changedCount += 1;
      }
    }
    return { canvases, sliderCount: sliders.length, changedCount };
  })()`);

  if (labInfo.canvases < 1 || labInfo.sliderCount < 2 || labInfo.changedCount < 1) {
    throw new Error(`Expected chart.js canvas & interactive scenario sliders on /us/lab: ${JSON.stringify(labInfo)}`);
  }
  await delay(500);
  await checkNoNaNOrUndefined(session, "us_lab_after_sliders");

  // Record to simulation ledger ("记入模拟账本")
  await session.clickByText("button", "记入模拟账本");
  await session.waitFor(
    `(document.body.innerText || "").includes("平仓")`,
    10000
  );
  await checkNoNaNOrUndefined(session, "us_lab_ledger_open");

  // Close position with review note ("平仓复盘" / "平仓")
  await session.clickByText("button", "平仓");
  await delay(300);

  const closedOk = await session.evalJs(`(() => {
    const dialog = document.querySelector('[role="dialog"]') || document.body;
    const inputs = Array.from(dialog.querySelectorAll("input, textarea"));
    const priceInput = inputs.find((i) => i.type === "number" || (i.placeholder || "").includes("平仓价"));
    const noteInput = inputs.find((i) => i.tagName === "TEXTAREA" || (i.placeholder || "").includes("复盘"));
    const setVal = (el, val) => {
      const proto = el.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
      const setter = Object.getOwnPropertyDescriptor(proto, "value")?.set;
      if (setter) setter.call(el, val);
      else el.value = val;
      el.dispatchEvent(new Event("input", { bubbles: true }));
      el.dispatchEvent(new Event("change", { bubbles: true }));
    };
    if (priceInput) setVal(priceInput, "3.25");
    if (noteInput) setVal(noteInput, "E2E 止盈平仓复盘验证");
    const confirmBtn = Array.from(dialog.querySelectorAll("button")).find((b) =>
      /确认平仓|提交复盘|确认/.test(b.innerText || "")
    );
    if (!confirmBtn) return false;
    confirmBtn.click();
    return true;
  })()`);

  if (!closedOk) {
    throw new Error("Could not submit close-and-review dialog in simulation ledger");
  }
  await session.waitFor(
    `!/已完结 \\(0\\)/.test(document.body.innerText || "") && (document.body.innerText || "").includes("已完结 (")`,
    10000
  );
  await session.clickByText("button", "已完结");
  await session.waitFor(
    `(document.body.innerText || "").includes("E2E 止盈平仓复盘验证")`,
    10000
  );

  await checkViewportOverflow(session, undefined, "us_lab_and_ledger");
  await checkNoNaNOrUndefined(session, "us_lab_ledger_closed");
  await checkForbiddenTerms(session, "us", "us_lab_and_ledger");
  await checkNoLeaks(session, { maxOpenWs: 1, contextLabel: "us_lab_and_ledger" });

  return { username: user.username, labInfo };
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
  await session.clickByText("button", "搜股");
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

  // 3. Click "美股" in TopWorkstationBar capsule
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
