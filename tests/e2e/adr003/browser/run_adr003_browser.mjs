#!/usr/bin/env node
/**
 * Headless Chrome CDP E2E runner for PGC-AI ADR-003.
 * Usage:
 *   node tests/e2e/adr003/browser/run_adr003_browser.mjs --web-url http://127.0.0.1:13001 --api-url http://127.0.0.1:18001 [--scenario ALL|<name>] [--json-out report.json]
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
} from "./checks.mjs";

function parseArgs(argv) {
  const args = {
    webUrl: (process.env.PGC_E2E_WEB_URL || "http://127.0.0.1:13001").replace(/\/$/, ""),
    apiUrl: (process.env.PGC_E2E_API_URL || "http://127.0.0.1:18001").replace(/\/$/, ""),
    scenario: "ALL",
    jsonOut: "",
  };
  const requireArg = (idx, flag) => {
    const val = argv[idx + 1];
    if (!val || val.startsWith("--")) {
      console.error(`Error: ${flag} requires a value`);
      process.exit(2);
    }
    return val;
  };
  for (let i = 2; i < argv.length; i += 1) {
    const flag = argv[i];
    if (flag === "--web-url") {
      args.webUrl = requireArg(i, flag).replace(/\/$/, "");
      i += 1;
    } else if (flag === "--api-url") {
      args.apiUrl = requireArg(i, flag).replace(/\/$/, "");
      i += 1;
    } else if (flag === "--scenario") {
      args.scenario = requireArg(i, flag);
      i += 1;
    } else if (flag === "--json-out") {
      args.jsonOut = requireArg(i, flag);
      i += 1;
    } else if (flag === "-h" || flag === "--help") {
      console.log("Usage: run_adr003_browser.mjs [--web-url URL] [--api-url URL] [--scenario ALL|<name>] [--json-out FILE]");
      process.exit(0);
    } else {
      console.error(`Unknown option: ${flag}`);
      process.exit(2);
    }
  }
  return args;
}

async function typeIntoFirstMatch(session, selectors, value) {
  for (const sel of selectors) {
    try {
      await session.typeIntoSelector(sel, value);
      return sel;
    } catch (err) {
      if (!(err instanceof Error) || !err.message.startsWith("Input not found:")) {
        throw err;
      }
    }
  }
  throw new Error(`No matching input found for selectors: ${JSON.stringify(selectors)}`);
}

async function apiJson(url, options = {}) {
  const res = await fetch(url, options);
  const text = await res.text();
  let data = null;
  try { data = JSON.parse(text); } catch { data = text; }
  return { status: res.status, ok: res.ok, data, headers: res.headers };
}

async function loginAdminApi(apiUrl) {
  const username = process.env.PGC_E2E_ADMIN_USERNAME || process.env.ADMIN_BOOTSTRAP_USERNAME || "";
  const password = process.env.PGC_E2E_ADMIN_PASSWORD || process.env.ADMIN_BOOTSTRAP_PASSWORD || "";
  if (!username || !password) throw new Error("Admin bootstrap credentials missing in env");
  const res = await apiJson(`${apiUrl}/api/v1/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password }),
  });
  if (!res.ok) throw new Error(`Admin login failed: ${res.status} ${JSON.stringify(res.data)}`);
  return { username, password, token: res.data.access_token, user: res.data.user };
}

async function registerTraderApi(apiUrl, suffix = "") {
  const uniq = `${Date.now()}_${Math.floor(Math.random() * 10000)}${suffix}`;
  const username = `a3_ui_${uniq}`.toLowerCase();
  const password = `Trd!${uniq}xy`;
  const res = await apiJson(`${apiUrl}/api/v1/auth/register`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password, display_name: `界面测试_${uniq.slice(-4)}` }),
  });
  if (!res.ok) throw new Error(`Register trader failed: ${res.status} ${JSON.stringify(res.data)}`);
  return { username, password, token: res.data.access_token, user: res.data.user };
}

async function browserLogin(session, webUrl, username, password, { expectPathNotLogin = true } = {}) {
  await session.navigate(`${webUrl}/login`, 900);
  await session.waitFor(`document.querySelector('input') !== null`, 10000);
  const filled = await session.evalJs(`(() => {
    const inputs = Array.from(document.querySelectorAll("input"));
    const userInput = inputs.find((i) => i.name === "username" || (i.placeholder || "").includes("用户名") || i.type === "text") || inputs[0];
    const passInput = inputs.find((i) => i.type === "password") || inputs[1];
    if (!userInput || !passInput) return false;
    const setVal = (el, val) => {
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set;
      if (setter) setter.call(el, val); else el.value = val;
      el.dispatchEvent(new Event("input", { bubbles: true }));
      el.dispatchEvent(new Event("change", { bubbles: true }));
    };
    setVal(userInput, ${JSON.stringify(username)});
    setVal(passInput, ${JSON.stringify(password)});
    const btn = Array.from(document.querySelectorAll("button")).find((b) => b.type === "submit" || (b.innerText || "").includes("登录"));
    if (!btn) return false;
    btn.click();
    return true;
  })()`);
  if (!filled) throw new Error("Could not fill /login form");
  if (expectPathNotLogin) {
    await session.waitFor(`!window.location.pathname.startsWith("/login")`, 12000);
  }
  await delay(600);
}

async function scenarioAuthInviteGate(session, { webUrl, apiUrl }) {
  session.clearErrors();
  const admin = await loginAdminApi(apiUrl);
  try {
    await apiJson(`${apiUrl}/api/v1/admin/settings`, {
      method: "PUT",
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${admin.token}` },
      body: JSON.stringify({ registration_mode: "invite_only" }),
    });
    const batch = await apiJson(`${apiUrl}/api/v1/admin/codes/batch`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${admin.token}` },
      body: JSON.stringify({ code_type: "INVITE", count: 1, max_uses: 1 }),
    });
    const inviteList = batch.data?.codes ?? batch.data?.items ?? [];
    const inviteCode = inviteList[0]?.code ?? inviteList[0]?.plaintext_code ?? inviteList[0] ?? "";
    if (!inviteCode) throw new Error(`No invite code returned: ${JSON.stringify(batch.data)}`);

    await session.navigate(`${webUrl}/register`, 1000);
    await session.waitFor(`document.querySelector('input') !== null`, 10000);
    const hasInviteInput = await session.evalJs(`(() => {
      const txt = document.body.innerText || "";
      const hasInput = Array.from(document.querySelectorAll("input")).some((i) =>
        (i.name || "").includes("invite") || (i.placeholder || "").includes("邀请码")
      );
      return hasInput || txt.includes("邀请码");
    })()`);
    if (!hasInviteInput) throw new Error("Expected invite_code input when registration_mode=invite_only");

    const uniq = `${Date.now()}_${Math.floor(Math.random() * 1000)}`;
    const newUser = `a3_inv_${uniq}`.toLowerCase();
    const newPass = `Inv!${uniq}xy`;
    await session.evalJs(`(() => {
      const inputs = Array.from(document.querySelectorAll("input"));
      const setVal = (el, val) => {
        const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set;
        if (setter) setter.call(el, val); else el.value = val;
        el.dispatchEvent(new Event("input", { bubbles: true }));
        el.dispatchEvent(new Event("change", { bubbles: true }));
      };
      const userEl = inputs.find((i) => i.name === "username" || (i.placeholder || "").includes("用户名")) || inputs[0];
      const passEl = inputs.find((i) => i.type === "password");
      const invEl = inputs.find((i) => (i.name || "").includes("invite") || (i.placeholder || "").includes("邀请码"));
      if (userEl) setVal(userEl, ${JSON.stringify(newUser)});
      if (passEl) setVal(passEl, ${JSON.stringify(newPass)});
      if (invEl) setVal(invEl, ${JSON.stringify(inviteCode)});
      const btn = Array.from(document.querySelectorAll("button")).find((b) => b.type === "submit" || (b.innerText || "").includes("注册"));
      btn?.click();
    })()`);
    await session.waitFor(`!window.location.pathname.startsWith("/register")`, 12000);

    await apiJson(`${apiUrl}/api/v1/admin/settings`, {
      method: "PUT",
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${admin.token}` },
      body: JSON.stringify({ registration_mode: "closed" }),
    });
    await session.navigate(`${webUrl}/register`, 900);
    const closedText = await session.evalJs(`document.body.innerText || ""`);
    if (!/关闭|暂停|邀请|仅限管理员/.test(closedText)) {
      throw new Error(`Expected closed registration notice on /register, got: ${closedText.slice(0, 200)}`);
    }

    await checkNoNaNOrUndefined(session, "auth_invite_gate");
    await checkForbiddenTerms(session, "cn_a", "auth_invite_gate");
    await checkNoLeaks(session, { maxOpenWs: 1, contextLabel: "auth_invite_gate" });
    return { inviteUser: newUser };
  } finally {
    await apiJson(`${apiUrl}/api/v1/admin/settings`, {
      method: "PUT",
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${admin.token}` },
      body: JSON.stringify({ registration_mode: "open" }),
    });
  }
}

async function scenarioSettingsCleanupColorToggle(session, { webUrl, apiUrl }) {
  session.clearErrors();
  const trader = await registerTraderApi(apiUrl, "_set");
  await browserLogin(session, webUrl, trader.username, trader.password);

  await session.navigate(`${webUrl}/`, 1000);
  await checkColorScheme(session, "red-up", "default_red_up");

  await session.evalJs(`(() => {
    const btns = Array.from(document.querySelectorAll("header button"));
    const avatarBtn = btns.find((b) => (b.innerText || "").includes("界面测试") || (b.innerText || "").includes(${JSON.stringify(trader.username)})) || btns[btns.length - 1];
    avatarBtn.click();
  })()`);
  await delay(250);

  const menuCheck = await session.evalJs(`(() => {
    const txt = document.body.innerText || "";
    return {
      hasPrefs: txt.includes("看盘偏好设置"),
      hasAccount: txt.includes("个人中心"),
      hasAdmin: txt.includes("管理后台"),
    };
  })()`);
  if (!menuCheck.hasPrefs || !menuCheck.hasAccount || menuCheck.hasAdmin) {
    throw new Error(`Unexpected trader TopWorkstationBar menu items: ${JSON.stringify(menuCheck)}`);
  }

  await session.clickByText("button", "看盘偏好设置");
  await session.waitFor(`document.querySelector('[role="dialog"]') !== null`, 6000);
  const dialogText = await session.evalJs(`document.querySelector('[role="dialog"]').innerText || ""`);
  for (const banned of ["同步全市场", "刷新近 20 日行情", "模型接口地址", "访问密钥", "保存 AI 模型配置"]) {
    if (dialogText.includes(banned)) {
      throw new Error(`SettingsModal still contains removed ops text: ${banned}`);
    }
  }

  await session.clickByText('[role="dialog"] button', "绿涨红跌");
  await delay(300);
  await checkColorScheme(session, "green-up", "toggled_green_up");
  await session.clickByText('[role="dialog"] button', "红涨绿跌");
  await delay(300);
  await checkColorScheme(session, "red-up", "restored_red_up");
  await session.dispatchShortcut("Escape");

  await checkNoNaNOrUndefined(session, "settings_cleanup");
  await checkForbiddenTerms(session, "cn_a", "settings_cleanup");
  await checkNoLeaks(session, { maxOpenWs: 1, contextLabel: "settings_cleanup" });
  return { menuCheck };
}

async function scenarioAccount4Tabs(session, { webUrl, apiUrl }) {
  session.clearErrors();
  const admin = await loginAdminApi(apiUrl);
  const trader = await registerTraderApi(apiUrl, "_acct");
  const codeRes = await apiJson(`${apiUrl}/api/v1/admin/codes/batch`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${admin.token}` },
    body: JSON.stringify({ code_type: "MEMBERSHIP", count: 1, plan_code: "pro", duration_days: 30, max_uses: 1 }),
  });
  const proList = codeRes.data?.codes ?? codeRes.data?.items ?? [];
  const proCode = proList[0]?.code ?? proList[0]?.plaintext_code ?? proList[0] ?? "";

  await browserLogin(session, webUrl, trader.username, trader.password);
  await session.navigate(`${webUrl}/account`, 1000);

  for (const tabLabel of ["会员与兑换码", "额度与用量", "账号安全与登录设备", "站内通知"]) {
    await session.clickByText("button, [role='tab']", tabLabel);
    await delay(350);
    await checkNoNaNOrUndefined(session, `account_${tabLabel}`);
  }

  await session.clickByText("button, [role='tab']", "会员与兑换码");
  await delay(250);
  if (proCode) {
    await typeIntoFirstMatch(
      session,
      ['input[placeholder*="兑换"]', 'input[placeholder*="卡密"]', '[role="tabpanel"] input'],
      proCode
    );
    await session.clickByText("button", "兑换");
    await session.waitFor(`(document.body.innerText || "").includes("专业版")`, 8000);
  }

  await checkForbiddenTerms(session, "cn_a", "account_4_tabs");
  await checkNoLeaks(session, { maxOpenWs: 1, contextLabel: "account_4_tabs" });
  return { redeemed: Boolean(proCode) };
}

async function scenarioAdminRbacAnd7Modules(session, { webUrl, apiUrl }) {
  session.clearErrors();
  const trader = await registerTraderApi(apiUrl, "_nonadmin");
  await browserLogin(session, webUrl, trader.username, trader.password);
  await session.navigate(`${webUrl}/admin`, 1000);
  await session.waitFor(`!window.location.pathname.startsWith("/admin")`, 8000);

  const admin = await loginAdminApi(apiUrl);
  await browserLogin(session, webUrl, admin.username, admin.password);
  const routes = [
    "/admin", "/admin/users", "/admin/membership", "/admin/logs",
    "/admin/ai-usage", "/admin/announcements", "/admin/ops",
  ];
  for (const route of routes) {
    await session.navigate(`${webUrl}${route}`, 1000);
    await session.waitFor(`(document.body.innerText || "").trim().length > 20`, 8000);
    const check = await session.evalJs(`(() => {
      const txt = document.body.innerText || "";
      return {
        hasReturnTerminal: txt.includes("返回看盘终端"),
        hasIndexStrip: txt.includes("科50") && txt.includes("上证"),
      };
    })()`);
    if (!check.hasReturnTerminal) throw new Error(`Missing '返回看盘终端' on ${route}`);
    if (check.hasIndexStrip) throw new Error(`Market index strip leaked into ${route}`);
    await checkNoNaNOrUndefined(session, `admin_${route}`);
    await checkNoLeaks(session, { maxOpenWs: 0, forbidTradingWs: true, contextLabel: `admin_${route}` });
  }
  return { modulesChecked: routes.length };
}

async function scenarioWsForceLogoutLive(session, { webUrl, apiUrl }) {
  session.clearErrors();
  const admin = await loginAdminApi(apiUrl);
  const trader = await registerTraderApi(apiUrl, "_wslive");
  await browserLogin(session, webUrl, trader.username, trader.password);
  await session.navigate(`${webUrl}/`, 1200);

  const wsDeadline = Date.now() + 10000;
  while (Date.now() < wsDeadline) {
    if (session.getOpenWebSockets().some((w) => w.url.includes("/ws/v1/intraday-flash"))) break;
    await delay(200);
  }
  const initialWs = session.getOpenWebSockets().filter((w) => w.url.includes("/ws/v1/intraday-flash"));
  if (initialWs.length === 0) throw new Error("Expected active /ws/v1/intraday-flash WebSocket on /");

  const kickRes = await apiJson(`${apiUrl}/api/v1/admin/users/${trader.user.user_id}/force-logout`, {
    method: "POST",
    headers: { Authorization: `Bearer ${admin.token}` },
  });
  if (!kickRes.ok) throw new Error(`Admin force-logout failed: ${kickRes.status}`);

  const closeDeadline = Date.now() + 8000;
  while (Date.now() < closeDeadline) {
    const openNow = session.getOpenWebSockets().filter((w) => w.url.includes("/ws/v1/intraday-flash"));
    if (openNow.length === 0) break;
    await delay(200);
  }
  await delay(5000);
  const reconnectedWs = session.getOpenWebSockets().filter((w) => w.url.includes("/ws/v1/intraday-flash"));
  if (reconnectedWs.length > 0) {
    throw new Error(`WebSocket unexpectedly reconnected after force_logout: ${JSON.stringify(reconnectedWs)}`);
  }
  const sawFrame = session.wsFramesReceived.some((f) => f.payloadData.includes("force_logout"));
  return { sawForceLogoutFrame: sawFrame, openAfter5s: reconnectedWs.length };
}

const SCENARIOS = {
  auth_invite_gate: scenarioAuthInviteGate,
  settings_cleanup_color_toggle: scenarioSettingsCleanupColorToggle,
  account_4_tabs: scenarioAccount4Tabs,
  admin_rbac_and_7_modules: scenarioAdminRbacAnd7Modules,
  ws_force_logout_live: scenarioWsForceLogoutLive,
};

async function main() {
  const args = parseArgs(process.argv);
  const selected = args.scenario === "ALL" ? Object.keys(SCENARIOS) : [args.scenario];
  for (const name of selected) {
    if (!SCENARIOS[name]) {
      console.error(`Unknown scenario "${name}". Available: ${Object.keys(SCENARIOS).join(", ")}`);
      process.exit(2);
    }
  }
  const results = [];
  let failed = 0;
  for (const name of selected) {
    const session = await launchHeadlessChrome({ width: 1440, height: 900 });
    const t0 = Date.now();
    try {
      const detail = await SCENARIOS[name](session, { webUrl: args.webUrl, apiUrl: args.apiUrl });
      results.push({ scenario: name, status: "passed", durationMs: Date.now() - t0, detail });
    } catch (err) {
      failed += 1;
      results.push({ scenario: name, status: "failed", durationMs: Date.now() - t0, error: err instanceof Error ? err.message : String(err) });
    } finally {
      await session.close();
    }
  }
  const summary = { webUrl: args.webUrl, apiUrl: args.apiUrl, total: results.length, passed: results.length - failed, failed, results };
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
