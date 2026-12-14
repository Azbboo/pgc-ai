/** Option draft, simulation and paper ledger review in a disposable profile. */
import { randomBytes } from "node:crypto";
import { setTimeout as delay } from "node:timers/promises";
import { checkForbiddenTerms, checkNoLeaks, checkNoNaNOrUndefined, checkViewportOverflow } from "./checks.mjs";

async function registerAndLoginTrader(session, { webUrl, apiUrl }) {
  const uniq = `${Date.now()}_${Math.floor(Math.random() * 10000)}`;
  const username = `e2e_trader_${uniq}`;
  const password = randomBytes(24).toString("base64url") + "7X!";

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
    throw new Error(`Failed to register ephemeral E2E trader: ${regRes.status}`);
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
  return { username };
}

export async function scenarioUsLabAndLedger(session, { webUrl, apiUrl }) {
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

  await session.clickByText("button", "记入模拟账本");
  await session.waitFor(`document.querySelector('[role="dialog"]')?.innerText.includes("核对模拟开仓")`);
  const legs = await session.evalJs(`document.querySelectorAll('[role="dialog"] ol li').length`);
  if (!legs) throw new Error("No legs to confirm");
  await session.clickByText('[role="dialog"] button', "确认模拟开仓");
  await session.waitFor(
    `[...document.querySelectorAll("button")].some(b => b.innerText.trim() === "平仓" && !b.disabled)`,
    10000
  );
  await checkNoNaNOrUndefined(session, "us_lab_ledger_open");

  // Close position with review note ("平仓复盘" / "平仓")
  await session.clickByText("button", "平仓");
  await delay(300);

  await session.waitFor(`document.querySelector("#us-exit")?.value === ""`);
  await session.typeIntoSelector("#us-exit", "3.25");
  await session.typeIntoSelector("#us-close-note", "E2E 止盈平仓复盘验证");
  await session.clickByText('[role="dialog"] button', "确认平仓");
  await session.waitFor(`!document.querySelector("#us-exit")`);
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
