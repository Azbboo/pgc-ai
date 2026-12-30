import React, { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { expect, vi } from "vitest";
import type { HotmoneyReviewPayload } from "@/types/review";

export class MiniNode {
  nodeType: number;
  parentNode: MiniEl | null = null;
  childNodes: MiniNode[] = [];
  nodeValue = "";
  constructor(nodeType: number) { this.nodeType = nodeType; }
  get ownerDocument() { return activeDoc; }
  get firstChild(): MiniNode | null { return this.childNodes[0] ?? null; }
  get lastChild(): MiniNode | null { return this.childNodes.at(-1) ?? null; }
  get nextSibling(): MiniNode | null {
    if (!this.parentNode) return null;
    const i = this.parentNode.childNodes.indexOf(this);
    return i >= 0 ? this.parentNode.childNodes[i + 1] ?? null : null;
  }
  get textContent(): string {
    return this.childNodes.length ? this.childNodes.map((c) => c.textContent).join("") : this.nodeValue;
  }
  set textContent(v: string) { this.nodeValue = String(v ?? ""); this.childNodes = []; }
}

export class MiniEl extends MiniNode {
  tagName: string;
  attrs: Record<string, string> = {};
  disabled = false;
  value = "";
  checked = false;
  listeners = new Map<string, Set<(e: unknown) => void>>();
  style: Record<string, string> = {};
  scrollTop = 0;
  clientWidth = 600;
  clientHeight = 400;
  constructor(tag: string) { super(1); this.tagName = tag.toUpperCase(); }
  get children(): MiniEl[] {
    return this.childNodes.filter((c): c is MiniEl => c instanceof MiniEl);
  }
  appendChild(c: MiniNode) {
    if (c.parentNode) c.parentNode.removeChild(c);
    c.parentNode = this; this.childNodes.push(c); return c;
  }
  insertBefore(c: MiniNode, before: MiniNode | null) {
    if (!before) return this.appendChild(c);
    if (c.parentNode) c.parentNode.removeChild(c);
    const idx = this.childNodes.indexOf(before);
    c.parentNode = this;
    if (idx < 0) this.childNodes.push(c); else this.childNodes.splice(idx, 0, c);
    return c;
  }
  removeChild(c: MiniNode) {
    const i = this.childNodes.indexOf(c);
    if (i >= 0) this.childNodes.splice(i, 1);
    c.parentNode = null; return c;
  }
  setAttribute(k: string, v: string) {
    this.attrs[k] = String(v);
    if (k === "disabled") this.disabled = true;
  }
  setAttributeNS(_ns: string | null, k: string, v: string) { this.setAttribute(k, v); }
  removeAttribute(k: string) {
    delete this.attrs[k];
    if (k === "disabled") this.disabled = false;
  }
  removeAttributeNS(_ns: string | null, k: string) { this.removeAttribute(k); }
  getAttribute(k: string) { return this.attrs[k] ?? null; }
  addEventListener(t: string, fn: (e: unknown) => void) {
    let s = this.listeners.get(t);
    if (!s) { s = new Set(); this.listeners.set(t, s); }
    s.add(fn);
  }
  removeEventListener(t: string, fn: (e: unknown) => void) { this.listeners.get(t)?.delete(fn); }
  scrollIntoView() {}
  scrollTo() {}
  focus() {}
  querySelector() { return null; }
  querySelectorAll() { return []; }
  getContext() {
    return new Proxy({}, {
      get: (_t, prop) => {
        if (prop === "measureText") return (s: string) => ({ width: String(s).length * 8 });
        if (prop === "createLinearGradient" || prop === "createRadialGradient") return () => ({ addColorStop: () => {} });
        return () => {};
      },
    });
  }
  getBoundingClientRect() { return { left: 0, top: 0, width: 600, height: 400, right: 600, bottom: 400 }; }
  findAllButtons(label?: string): MiniEl[] {
    const out: MiniEl[] = [];
    if (this.tagName === "BUTTON" && (!label || this.textContent.includes(label))) out.push(this);
    for (const c of this.childNodes) {
      if (c instanceof MiniEl) out.push(...c.findAllButtons(label));
    }
    return out;
  }
  findButton(label: string): MiniEl | null { return this.findAllButtons(label)[0] ?? null; }
  findButtonByTitle(title: string): MiniEl | null {
    return this.findAllButtons().find((b) => b.attrs.title === title || b.attrs["aria-label"] === title) ?? null;
  }
}

let activeDoc: Record<string, unknown>;

export function installDomHarness() {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  vi.stubGlobal("React", React);
  activeDoc = {
    nodeType: 9,
    activeElement: null,
    createElement: (tag: string) => new MiniEl(tag),
    createElementNS: (_ns: string, tag: string) => new MiniEl(tag),
    createTextNode: (t: string) => { const n = new MiniNode(3); n.nodeValue = String(t); return n; },
    createComment: (t: string) => { const n = new MiniNode(8); n.nodeValue = String(t); return n; },
    documentElement: new MiniEl("html"),
    body: new MiniEl("body"),
    defaultView: null as unknown,
    addEventListener: () => {},
    removeEventListener: () => {},
  };
  const win = {
    document: activeDoc,
    location: { protocol: "http:", host: "127.0.0.1:3000", hostname: "127.0.0.1", pathname: "/review", search: "" },
    setTimeout,
    clearTimeout,
    requestAnimationFrame: (cb: () => void) => setTimeout(cb, 16),
    cancelAnimationFrame: (id: number) => clearTimeout(id),
    matchMedia: () => ({ matches: false, addEventListener: () => {}, removeEventListener: () => {} }),
    getComputedStyle: () => ({ getPropertyValue: () => "" }),
    addEventListener: () => {},
    removeEventListener: () => {},
    devicePixelRatio: 1,
    HTMLIFrameElement: class {},
    HTMLElement: MiniEl,
    Node: MiniNode,
  };
  activeDoc.defaultView = win;
  vi.stubGlobal("window", win);
  vi.stubGlobal("self", win);
  vi.stubGlobal("document", activeDoc);
  vi.stubGlobal("HTMLElement", MiniEl);
  vi.stubGlobal("HTMLIFrameElement", win.HTMLIFrameElement);
  vi.stubGlobal("Element", MiniEl);
  vi.stubGlobal("Node", MiniNode);
  vi.stubGlobal("SVGElement", MiniEl);
  vi.stubGlobal("ResizeObserver", class { observe() {} disconnect() {} });
  vi.stubGlobal("MutationObserver", class { observe() {} disconnect() {} });
}

const mountedCleanups = new Set<() => void>();

export function cleanupAllMounts() {
  for (const cleanup of Array.from(mountedCleanups)) {
    mountedCleanups.delete(cleanup);
    try {
      cleanup();
    } catch {
      // ignore double unmount
    }
  }
}

export function mountNode(client: QueryClient, node: React.ReactElement) {
  const container = new MiniEl("div");
  const root: Root = createRoot(container as unknown as Element);
  const render = (next: React.ReactElement) => {
    act(() => { root.render(React.createElement(QueryClientProvider, { client }, next)); });
  };
  let unmounted = false;
  const unmount = () => {
    if (unmounted) return;
    unmounted = true;
    mountedCleanups.delete(unmount);
    act(() => { root.unmount(); });
  };
  mountedCleanups.add(unmount);
  render(node);
  return {
    container,
    rerender: render,
    unmount,
  };
}

export function reactPropsOf(el: MiniEl): Record<string, unknown> {
  const propKey = Object.keys(el).find((k) => k.startsWith("__reactProps$"));
  return propKey ? ((el as unknown as Record<string, Record<string, unknown>>)[propKey] ?? {}) : {};
}

export function clickEl(btn: MiniEl) {
  const props = reactPropsOf(btn) as { onClick?: () => void; disabled?: boolean };
  expect(props.onClick).toBeTypeOf("function");
  if (props.disabled) return;
  props.onClick!();
}

export function forceClickEl(btn: MiniEl) {
  const props = reactPropsOf(btn) as { onClick?: () => void };
  expect(props.onClick).toBeTypeOf("function");
  props.onClick!();
}

export function makeTypedPanoramic(
  day = "2026-12-29",
  patch: Partial<HotmoneyReviewPayload> = {}
): HotmoneyReviewPayload {
  const base: HotmoneyReviewPayload = {
    trade_date: day,
    quote_date: day,
    emotion_header: {
      stage_key: "ferment",
      stage_label: "主线发酵",
      stage_index: 2,
      stages: [{ key: "ferment", label: "发酵", idx: 2 }],
      inflection_tag: "主升延续",
      temperature: 68,
      position_cap_pct: 60,
      tomorrow_expectation: "观察核心承接",
      one_liner: "主线发酵延续。",
      pulse_metrics: {
        coverage_note: "收盘样本完整",
        yes_sample_count: 50,
        yes_high_count: 10,
        up_count: 3200,
        down_count: 1800,
        flat_count: 100,
        red_ratio_pct: 64,
        turnover_yi: 18000,
        turnover_diff_yi: 1200,
        main_net_yi: 52,
        zt_count: 85,
        break_count: 15,
        break_rate_pct: 15,
        dt_count: 3,
        max_board: 5,
        one_word_count: 8,
        one_word_yi: 90,
        yes_zt_avg_pct: 2.8,
        yes_zt_open_pct: 1.4,
        yes_zt_red_rate: 70,
        yes_high_avg_pct: 3.1,
        l1_to_2_rate: 25,
        l2_up_rate: 45,
        big_noodle_count: 4,
        feel_tag: "涨多跌少",
      },
      cycle_15d: [],
    },
    mainline_and_height: {
      mainlines: [{
        theme_symbol: "SUB_COMPUTE",
        theme_name: "算力硬件",
        rank: 1,
        tier_tag: "持续主线",
        trend_pos: "多头主升",
        pct_chg: 4.82,
        main_net_yi: 18.6,
        zt_count: 7,
        strength: 92,
        catalyst_reason: "算力资本开支指引超预期",
        battle_summary: "核心容量领涨",
        strength_source: "细分赛道",
        mainline_continuation: true,
        trend_evidence: {
          cum_5d_pct: null,
          cum_10d_pct: null,
          prior_9d_pct: null,
          net_5d_yi: null,
          top_days_5d: 4,
          evidence_text: "近十日记录不足",
          coverage_note: "近十日记录不足，未确认多头趋势。",
        },
        roles: [{
          symbol: "600101.SH",
          code: "600101",
          name: "算力中军",
          role: "容量中军",
          role_tone: "up",
          pct_chg: 6.2,
          amount_yi: 45,
          boards: 0,
          first_time: "",
          fd_amount_yi: 0,
          is_break: false,
          tag_note: "",
        }],
      }],
      height_battle: {
        space_dragons: [],
        yesterday_high_feedback: [],
        ladder_gaps: [],
        gap_alert: "",
        relay_difficulty: "连板反馈",
        relay_verdict: "前排承接良好",
      },
    },
    capital_camps: {
      data_date: day,
      has_lhb_data: false,
      has_etf_flow: false,
      dominant_style: "",
      dominant_summary: "",
      camps: [],
      multi_day_accumulations: [],
      resonance_locks: [],
      sector_money_resonance: [],
      capital_traps: [],
    },
    focus_watchlist: {
      risk_status: "READY",
      risk_version: 2,
      blocked_symbols: ["600199.SH", "600201.SH"],
      hard_blocked_symbols: ["600199.SH"],
      soft_warning_symbols: ["600201.SH"],
      ai_judge: {
        status: "COMPLETED",
        run_id: "run-20261229-01",
        kind: "MANUAL",
        model_invoked: true,
        model_used: "收盘联合研判",
        note: "",
        stale: false,
        observed_at: "2026-12-29T09:25:00Z",
        cutoff_at: "2026-12-29T09:30:00Z",
        published_at: "2026-12-29T11:00:00Z",
        market_mainline_summary: "算力硬件主线持续领涨，聚焦前排核心承接。",
      },
      quota_policy: {
        A: 4, B: 4, C: 2, stage_key: "ferment", index_regime: "BULL", ban_1b_resonance_today: false,
        note: "观察上限为合力核心 4 只、趋势低吸 4 只、竞价弱转强 2 只。",
      },
      tier_a: [{
        symbol: "600101.SH", code: "600101", name: "算力中军", industry: "通信设备", close: 42.5, pct_chg: 6.2,
        tier: "A", badges: ["机构游资共振"], evidence: "算力硬件 · 机构与高可信游资净买 12500.0 万元。",
        watch_anchor: "明早 09:25 核对竞价承接，高开超过 5% 不追", risk_line: "跌破今日低点或五日线则放弃",
        mainline_tag: "算力硬件", ai_verdict: "PROMOTE", mainline_role: "容量中军",
        ai_reason: "机构与高可信游资共振加仓，核心承接稳固。", invalidation: "跌破 5 日线且放量转弱即放弃",
      }],
      tier_b: [{
        symbol: "600102.SH", code: "600102", name: "光模块核心", industry: "光通信", close: 31.8, pct_chg: 3.1,
        tier: "B", badges: ["主线中军"], evidence: "算力硬件 · 趋势回踩企稳。",
        watch_anchor: "回踩五日线看缩量企稳", risk_line: "放量跌破支撑放弃",
        mainline_tag: "算力硬件", ai_verdict: "KEEP", mainline_role: "产业链扩散",
        ai_reason: "主线趋势保持完好，具备补涨辨识度。", invalidation: "失守 10 日线则退出观察",
      }],
      tier_c: [{
        symbol: "600201.SH", code: "600201", name: "断板分歧标", industry: "算力", close: 19.6, pct_chg: 2.8,
        tier: "C", badges: ["主线分歧"], evidence: "算力硬件 · 盘中曾开板，次日竞价待核。",
        watch_anchor: "仅作次日 09:25 竞价 +1%~+4.5% 弱转强观察", risk_line: "竞价转弱低开即刻放弃",
        mainline_tag: "算力硬件", ai_verdict: "DEMOTE", mainline_role: "弹性先锋",
        ai_reason: "盘中分歧加大，下调至竞价核验观察。", invalidation: "竞价低开翻绿直接放弃",
      }],
      avoid_zone: [{
        symbol: "600199.SH", code: "600199", name: "硬禁跌停股", industry: "综合", close: 8.1, pct_chg: -10,
        tags: ["跌停核按钮"], reason: "封死跌停且散户席位集中接盘", risk_line: "明日禁止接力，等待风险解除。",
      }],
      rejected_items: [{
        symbol: "600399.SH", code: "600399", name: "蹭概念杂毛", mainline_tag: "算力硬件",
        ai_reason: "公告无实质算力业务落地，纯情绪跟风已降噪剔除。", ai_verdict: "REJECT",
      }],
      summary: {
        tier_a_count: 1, tier_b_count: 1, tier_c_count: 1, avoid_count: 1,
        emotion_stance: "发酵期聚焦主线，结合板块扩散决定仓位。",
        quota_note: "观察上限为合力核心 4 只、趋势低吸 4 只、竞价弱转强 2 只。",
      },
    },
    dragon_tiger: {
      data_date: day,
      has_seat_detail: false,
      summary_stats: {
        total_stocks: 0, hotmoney_buy_stocks: 0, inst_buy_stocks: 0,
        lasa_warn_stocks: 0, suspect_warn_stocks: 0, active_traders_count: 0, high_conf_traders_count: 0,
      },
      active_traders: [],
      listed_stocks: [],
    },
    flow_map: {
      trade_date: day,
      summary: { high_conf_links: 0, suspect_links: 0, quant_links: 0, lasa_links: 0, buy_total_yi: 0, sell_total_yi: 0 },
      capital_nodes: [],
      theme_nodes: [],
      stock_nodes: [],
      links: [],
    },
    noodle_warnings: {
      loss_summary: "",
      noodle_stats: { broken_count: 0, dt_count: 1, deep_retrace_count: 0, high_nuke_count: 1 },
      broken_boards: [],
      limit_downs_and_nukes: [
        {
          symbol: "600199.SH", code: "600199", name: "硬禁跌停股", industry: "综合",
          pct_chg: -10, amount_yi: 8.4, trap_reason: "收盘封死跌停", risk_tag: "跌停核按钮", is_limit_down: true,
        },
        {
          symbol: "600201.SH", code: "600201", name: "断板分歧标", industry: "算力",
          pct_chg: -5.2, amount_yi: 12, trap_reason: "昨日 3 板高标今日断板大跌 -5.2%", risk_tag: "高标断板核", is_limit_down: false,
        },
      ],
      deep_retrace_traps: [],
    },
    play_script: {
      headline: "主线发酵",
      regime_preset: "发酵期",
      main_theme_line: "算力硬件",
      market_read: "主线资金聚焦",
      first_hand_plan: "紧盯核心",
      second_hand_plan: "看竞价承接",
      avoid_list_note: "远离跌停",
      anchors: [],
      full_review_text: "【2026-12-29 每日盘后实战简报】\n一、市场情绪\n二、主线方向",
    },
  };
  return { ...base, ...patch };
}
