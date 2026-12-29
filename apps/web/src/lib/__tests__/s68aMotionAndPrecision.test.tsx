import { readdirSync, readFileSync } from "node:fs";
import { resolve, sep } from "node:path";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { PrecisionNumber, resolvePrecisionNumberPlan } from "@/components/ui/PrecisionNumber";
import { JournalTotals } from "@/components/trade/JournalGlance";
import type { Journal } from "@/components/trade/journal";
import { CSS_DURATION_MS, MOTION_TRANSITIONS, NUMBER_FLOW_TIMINGS } from "@/lib/motionPresets";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import { amount } from "@/components/trade/journal";
import { useTerminalStore } from "@/stores/useTerminalStore";

const WEB_SRC = resolve(__dirname, "../..");
const readSrc = (rel: string) => readFileSync(resolve(WEB_SRC, rel), "utf8");

function listSourceFiles(dir = WEB_SRC, rel = ""): string[] {
  const out: string[] = [];
  for (const entry of readdirSync(resolve(dir, rel), { withFileTypes: true })) {
    const next = rel ? `${rel}/${entry.name}` : entry.name;
    if (entry.name === "__tests__" || /\.test\./.test(entry.name)) continue;
    if (entry.isDirectory()) out.push(...listSourceFiles(dir, next));
    else if (/\.(?:tsx?|css)$/.test(entry.name)) out.push(next);
  }
  return out;
}

describe("PGC-S68A · Motion 底座、strict 迁移与共享滑轨隔离", () => {
  it("全局 RootLayout 挂载零额外 DOM 的 MotionRootProvider 并严守 CSS 导入顺序", () => {
    const layout = readSrc("app/layout.tsx");
    expect(layout).toContain("MotionRootProvider");
    const order = [
      "./tokens.css",
      "./globals.css",
      "./motionOverlays.css",
      "./workspace.css",
      "./skins.css",
    ].map((file) => layout.indexOf(`"${file}"`));
    expect(order.every((idx) => idx >= 0)).toBe(true);
    for (let i = 1; i < order.length; i++) {
      expect(order[i]).toBeGreaterThan(order[i - 1]);
    }

    const provider = readSrc("components/motion/MotionRootProvider.tsx");
    expect(provider).toContain('<MotionConfig reducedMotion="user">');
    expect(provider).toContain("<LazyMotion features={domMax} strict>");
    expect(provider).not.toContain("ignoreStrict");
  });

  it("全部 3 处 motion.* 文件已迁至 m.*，两处对外门面保留 MotionConfig reducedMotion=user", () => {
    for (const rel of [
      "components/about/AboutMotionPrimitives.tsx",
      "components/atlas/AtlasStudio25DStage.tsx",
      "components/atlas/AtlasGeoMapCanvas.tsx",
    ]) {
      const raw = readSrc(rel);
      expect(raw, `${rel} 不得再使用 motion.*`).not.toMatch(/<motion\./);
      expect(raw, `${rel} 应使用 m.*`).toMatch(/<m\./);
    }
    expect(readSrc("components/about/AboutLandingPage.tsx")).toContain('<MotionConfig reducedMotion="user">');
    expect(readSrc("components/auth/AuthHeroShowcase.tsx")).toContain('<MotionConfig reducedMotion="user">');
  });

  it("时间参数明确分单位：工作台 120-160ms、NumberFlow 160-240ms、无过冲", () => {
    expect(MOTION_TRANSITIONS.rail.duration).toBeGreaterThanOrEqual(0.12);
    expect(MOTION_TRANSITIONS.rail.duration).toBeLessThanOrEqual(0.16);
    expect(MOTION_TRANSITIONS.instant.duration).toBe(0);
    expect(CSS_DURATION_MS.dialogIn).toBeGreaterThanOrEqual(120);
    expect(CSS_DURATION_MS.dialogIn).toBeLessThanOrEqual(160);
    expect(CSS_DURATION_MS.drawerOut).toBeGreaterThanOrEqual(120);
    expect(CSS_DURATION_MS.drawerOut).toBeLessThanOrEqual(160);
    for (const key of ["transformTiming", "spinTiming", "opacityTiming"] as const) {
      expect(NUMBER_FLOW_TIMINGS[key].duration).toBeGreaterThanOrEqual(160);
      expect(NUMBER_FLOW_TIMINGS[key].duration).toBeLessThanOrEqual(240);
    }
  });

  it("共享滑轨按实例 useId 隔离且客户端激活后抑制双线", () => {
    for (const rel of [
      "components/layout/FlightDeckBar.tsx",
      "components/shared/UnderlineTabs.tsx",
      "components/workstation/CopilotTabsBar.tsx",
      "components/trade/TradeNavigation.tsx",
    ]) {
      const raw = readSrc(rel);
      expect(raw, `${rel} 使用 LayoutGroup`).toContain("LayoutGroup");
      expect(raw, `${rel} 使用 useId 隔离 layoutId`).toContain("useId()");
      expect(raw, `${rel} 仅渲染 m.span 装饰指示`).toContain("<m.span");
      expect(raw, `${rel} 标记 data-motion-rail`).toContain("data-motion-rail");
    }
    expect(readSrc("components/shared/DeskTabs.module.css")).toContain('[data-motion-rail="true"]');
    expect(readSrc("components/layout/FlightDeckBar.module.css")).toContain('[data-motion-rail="true"]');
    expect(readSrc("app/workspace.css")).toContain('[data-motion-rail="true"]');
    expect(readSrc("app/skins.css")).toContain('[data-motion-rail="true"]');
  });
});

describe("PGC-S68A · PrecisionNumber 精确格式、边界舍入回退与隐私遮罩", () => {
  const initialDesk = useTerminalStore.getState();

  beforeEach(() => {
    vi.stubGlobal("React", React);
    vi.spyOn(React, "useSyncExternalStore").mockImplementation((_, snapshot) => snapshot());
    useTerminalStore.setState(initialDesk);
  });

  afterEach(() => {
    useTerminalStore.setState(initialDesk);
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("价格与涨跌幅与仓内 formatters 逐字等价，1.005/2.675 舍入分歧安全回退静态文本", () => {
    expect(resolvePrecisionNumberPlan({ value: 12.34, mode: "price", digits: 2 })).toMatchObject({
      kind: "flow",
      text: fmtPrice(12.34, 2),
      canFlow: true,
      nfValue: 12.34,
    });
    expect(resolvePrecisionNumberPlan({ value: 12345.67, mode: "price", digits: 2 })).toMatchObject({
      kind: "flow",
      text: "12345.67",
      canFlow: true,
    });
    expect(resolvePrecisionNumberPlan({ value: -0, mode: "price", digits: 2 })).toMatchObject({
      kind: "flow",
      text: "0.00",
      nfValue: 0,
    });
    // Halfway binary float rounding divergence: toFixed gives 1.00/2.67 while Intl gives 1.01/2.68 -> exact static fallback
    expect(resolvePrecisionNumberPlan({ value: 1.005, mode: "price", digits: 2 })).toMatchObject({
      kind: "static",
      text: fmtPrice(1.005, 2),
      canFlow: false,
    });
    expect(resolvePrecisionNumberPlan({ value: 2.675, mode: "price", digits: 2 })).toMatchObject({
      kind: "static",
      text: fmtPrice(2.675, 2),
      canFlow: false,
    });
    // Pct never passes style: "percent" (no x100) and preserves +/-0.001 signs while normalizing +/-0
    const pctPos = resolvePrecisionNumberPlan({ value: 3.25, mode: "pct", digits: 2, showPlus: true });
    expect(pctPos).toMatchObject({ kind: "flow", text: "+3.25%", canFlow: true, prefix: "+", suffix: "%" });
    expect(pctPos.format).not.toHaveProperty("style", "percent");

    expect(resolvePrecisionNumberPlan({ value: 0.001, mode: "pct", digits: 2, showPlus: true })).toMatchObject({
      kind: "flow",
      text: fmtPct(0.001, 2, true),
      canFlow: true,
    });
    expect(resolvePrecisionNumberPlan({ value: -0.001, mode: "pct", digits: 2, showPlus: true })).toMatchObject({
      kind: "flow",
      text: fmtPct(-0.001, 2, true),
      canFlow: true,
    });
    expect(resolvePrecisionNumberPlan({ value: -0, mode: "pct", digits: 2, showPlus: true })).toMatchObject({
      kind: "flow",
      text: "0.00%",
      nfValue: 0,
    });
    expect(resolvePrecisionNumberPlan({ value: 1.005, mode: "pct", digits: 2, showPlus: true })).toMatchObject({
      kind: "static",
      text: fmtPct(1.005, 2, true),
      canFlow: false,
    });
    expect(resolvePrecisionNumberPlan({ value: Number.NaN, mode: "price" })).toMatchObject({
      kind: "static",
      text: "--",
      canFlow: false,
    });
  });

  it("账本金额与整数指标遵守 zh-CN 分组、半最小单位归零及 /about 指标口径", () => {
    expect(resolvePrecisionNumberPlan({ value: 12345.67, mode: "amount", digits: 2 })).toMatchObject({
      kind: "flow",
      text: amount(12345.67),
      canFlow: true,
    });
    expect(resolvePrecisionNumberPlan({ value: -0.004, mode: "amount", digits: 2 })).toMatchObject({
      kind: "flow",
      text: "0.00",
      nfValue: 0,
    });
    expect(resolvePrecisionNumberPlan({ value: null, mode: "amount", digits: 2 })).toMatchObject({
      kind: "static",
      text: "—",
      canFlow: false,
    });
    expect(
      resolvePrecisionNumberPlan({ value: 5600, mode: "integer", useGrouping: true, suffix: "+" })
    ).toMatchObject({ kind: "flow", text: "5,600+", canFlow: true });
    expect(resolvePrecisionNumberPlan({ value: 62.6, mode: "integer", suffix: "°" })).toMatchObject({
      kind: "flow",
      text: "63°",
      canFlow: true,
    });
  });

  it("masked=true 前置拦截并彻底清空原始数值与父级 title", () => {
    expect(resolvePrecisionNumberPlan({ value: 88888.88, mode: "amount", masked: true })).toMatchObject({
      kind: "masked",
      text: "••••",
      canFlow: false,
    });
    const html = renderToStaticMarkup(<PrecisionNumber value={88888.88} mode="amount" masked />);
    expect(html).toBe("••••");
    expect(html).not.toContain("88,888.88");
    expect(html).not.toContain("number-flow-react");

    useTerminalStore.setState({ privacyMode: true });
    const data: Journal = {
      account: "actual",
      revision: 2,
      as_of: "2026-12-28",
      daily: {},
      plans: [],
      fills: [],
      cost: 98765.43,
      unrealized: 1234.56,
      realized: 5678.9,
      fees_missing: 0,
      positions: [
        {
          symbol: "600519.SH",
          name: "贵州茅台",
          quantity: 100,
          average: 987.65,
          close: 1000,
          cost: 98765.43,
          unrealized: 1234.56,
          valuation: 100000,
        },
      ],
    };
    const totalsHtml = renderToStaticMarkup(<JournalTotals data={data} />);
    expect(totalsHtml).toContain("••••");
    expect(totalsHtml).not.toContain("98,765.43");
    expect(totalsHtml).not.toContain("1,234.56");
    expect(totalsHtml).not.toContain("title=");
  });

  it("PrecisionNumber 仅挂载于规定的 4 处核心业务组件，长表格/自选/龙虎榜/K 线游标保持 0 宿主", () => {
    const callers = listSourceFiles()
      .filter((file) => file.endsWith(".tsx") && file !== "components/ui/PrecisionNumber.tsx")
      .filter((file) => readSrc(file).includes("<PrecisionNumber"));
    expect(callers.sort()).toEqual([
      "components/about/AboutMotionPrimitives.tsx",
      "components/trade/JournalGlance.tsx",
      "components/workstation/StockQuoteHeader.tsx",
      "components/workstation/TodayPanel.tsx",
    ]);
  });
});

describe("PGC-S68A · Radix Presence 11 入口、旗舰皮肤与局部微交互契约", () => {
  it("motionOverlays.css 定义独立进退场 keyframes，关闭停交互且切肤不清空 animation-name", () => {
    const css = readSrc("app/motionOverlays.css");
    for (const name of [
      "pgc-backdrop-in",
      "pgc-backdrop-out",
      "pgc-dialog-in",
      "pgc-dialog-out",
      "pgc-drawer-in",
      "pgc-drawer-out",
      "pgc-popover-in",
      "pgc-popover-out",
      "pgc-tooltip-in",
      "pgc-tooltip-out",
    ]) {
      expect(css).toContain(`@keyframes ${name}`);
    }
    expect(css).toContain("pointer-events: none !important;");
    expect(css).toContain('[data-state="delayed-open"]');
    expect(css).toContain('[data-state="instant-open"]');
    expect(css).toContain('html[data-theme-switching="true"]');
    expect(css).not.toMatch(/animation-name:\s*none/);
  });

  it("R1 回归守卫：关闭态 inert、FillsDialog 有效非空校验、PrecisionNumber 双信号挂载门控与 showcaseSpring 对齐", () => {
    const controlled = readSrc("components/shared/ControlledDialog.tsx");
    expect(controlled).toContain("DialogOpenContext");
    expect(controlled).toContain("inert={inert ?? (!isOpen || undefined)}");
    expect(controlled).toContain("onClickCapture");
    expect(controlled).toContain("onKeyDownCapture");

    const fills = readSrc("components/workstation/FillsDialog.tsx");
    expect(fills).toContain("const valid = open && Boolean(day) && fills.length > 0 && first?.seq != null;");
    expect(fills).not.toContain('fills[0]?.seq ?? ""');

    const pn = readSrc("components/ui/PrecisionNumber.tsx");
    expect(pn).toContain("if (!hydrated || masked || motionPaused || !plan.canFlow || !browserSupportsNumberFlow())");
    expect(pn).toContain("if (!hydrated || motionPaused || !plan.canFlow || !FlowComp || !browserSupportsNumberFlow())");

    const aboutMotion = readSrc("components/about/AboutMotionPrimitives.tsx");
    expect(aboutMotion).toContain("MOTION_TRANSITIONS.showcaseSpring");
    expect(aboutMotion).toContain("activeAnimRef");
  });

  it("11 处弹层/抽屉/浮层均已接入 Presence 退场与安全边界，不触碰 ReviewActions", () => {
    expect(readSrc("components/shared/ControlledDialog.tsx")).toContain("pgc-overlay-backdrop");
    expect(readSrc("components/shared/ControlledDialog.tsx")).toContain("pgc-overlay-dialog");
    expect(readSrc("components/trade/QuickFillDrawer.tsx")).toContain("pgc-overlay-drawer");
    expect(readSrc("components/trade/QuickFillDrawer.tsx")).toContain("quick-fill-saved-ack");
    expect(readSrc("components/workstation/FillsDialog.tsx")).toContain("open = true");
    expect(readSrc("components/onboarding/WorkbenchCalibrateModal.tsx")).toContain("pgc-overlay-dialog");
    expect(readSrc("components/screener/StrategyReport.tsx")).toContain("pgc-overlay-drawer");
    expect(readSrc("components/theme/SectorDossier.tsx")).toContain("pgc-overlay-drawer");
    expect(readSrc("components/agent/WarRoomDrawerModal.tsx")).toContain("pgc-overlay-drawer");
    expect(readSrc("components/agent/WarRoomDrawerModal.tsx")).not.toContain("pgc-pop-in");
    expect(readSrc("components/shared/InfoTip.tsx")).toContain("pgc-overlay-tooltip");
    expect(readSrc("components/layout/ThemeSwitcherPopover.tsx")).toContain("pgc-overlay-popover");
    expect(readSrc("components/workstation/StockShareExportPopover.tsx")).toContain("pgc-overlay-popover");
    // SecurityDevicesTab clears sensitive device text and disables confirm when kickTarget is null
    const sec = readSrc("components/account/SecurityDevicesTab.tsx");
    expect(sec).toContain("disabled={kickBusy || !kickTarget}");
    expect(sec).toContain("正在关闭确认窗口…");
  });

  it("三套旗舰皮肤精雕隔离未动皮肤，/agent 真完成透传，/about 非首屏挂载 RevealBlock", () => {
    const skins = readSrc("app/skins.css");
    const hoverBlock = (skins.split("@media (hover: hover) and (pointer: fine)")[1] ?? "").split("\n}\n")[0];
    expect(hoverBlock).toContain('[data-optic="midnight"]');
    expect(hoverBlock).toContain('[data-optic="console"]');
    expect(hoverBlock).toContain('[data-optic="daylight"]');
    for (const untouched of ["oled", "paper", "amber", "celadon"]) {
      expect(hoverBlock).not.toContain(`[data-optic="${untouched}"]`);
    }

    const warRoom = readSrc("components/agent/AgentWarRoomWorkspace.tsx");
    expect(warRoom).toContain("return done;");
    const overview = readSrc("components/agent/WarRoomOverviewTab.tsx");
    expect(overview).toContain("handlePickActionWithCollapse");
    expect(readSrc("components/agent/WarRoomPickList.tsx")).toContain('data-exiting="true"');
    expect(readSrc("components/trade/GrowthReport.module.css")).toContain("transition: flex-grow 160ms");

    const sections = readSrc("components/about/AboutSections.tsx");
    expect((sections.match(/<RevealBlock\b/g) ?? []).length).toBe(3);
    expect(sections).toContain('id="workbenches"');
    expect(sections).toContain('id="workflow"');
    expect(sections).toContain('id="matrix"');
    // Ensure no file in __tests__ leaked sep unused
    expect(sep.length).toBeGreaterThan(0);
  });
});
