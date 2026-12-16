import React, { useEffect, type ReactElement, type ReactNode } from "react";
import { renderToStaticMarkup as render } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ApiClientErrorItem, ApiOpsAlertOverviewResponse } from "@pgc-ai/api-contract";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ClientErrorBoundary, ClientErrorListeners } from "@/components/shared/ClientErrorBoundary";
import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { adminApi } from "@/lib/adminApi";
import * as http from "@/lib/httpClient";
import {
  reportClientError, resetClientErrorDedup, sanitizeErrorRoute, sanitizeErrorText, shouldIgnoreClientError,
} from "@/lib/clientErrorTelemetry";
import { OpsAlertForm, OpsHealthAlertsCard } from "../OpsHealthAlertsCard";
import { OpsClientErrorsCard } from "../OpsClientErrorsCard";

vi.mock("next/navigation", () => ({ useRouter: () => ({ replace: vi.fn() }) }));
vi.mock("react", async (original) => ({
  ...await original<typeof import("react")>(), useEffect: vi.fn(),
}));

const user = { user_id: "u1", username: "desk", role: "admin", display_name: "盘手" };
const login = () => useAuthStore.getState().setAuth(user, "unit");
const overview: ApiOpsAlertOverviewResponse = {
  config: {
    enabled: true, provider: "dingtalk", webhook_configured: true, webhook_preview: "https://example.org/…",
    cooldown_minutes: 15, disk_threshold_pct: 85, stale_threshold_minutes: 10,
  },
  runtime: {
    disk_used_pct: 85, disk_free_gb: 46.2, recent_client_errors_24h: 3,
    intraday_freshness: { is_trading_session: true, status: "stale", stale_seconds: 780 },
    last_alert_at: "2026-12-16T03:12:00Z", last_alert_title: "行情采集中断",
  },
};
const item: ApiClientErrorItem = {
  event_id: "err1", created_at: "2026-12-16T03:13:00Z", username: "盘手", device_label: "手机",
  app_version: "", source: "window_error", route: "/trade?token=hidden", message: "图表异常 Bearer private",
  stack_summary: "调用位置 /chart.js?password=secret",
};

let client: QueryClient;
beforeEach(() => {
  vi.stubGlobal("React", React);
  vi.stubGlobal("window", Object.assign(new EventTarget(), { location: { pathname: "/trade" } }));
  vi.spyOn(React, "useSyncExternalStore").mockImplementation((_, get) => get());
  useAuthStore.setState(useAuthStore.getInitialState());
  useTerminalStore.setState({ pushToast: vi.fn() });
  client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } });
  resetClientErrorDedup();
});

afterEach(() => {
  client.clear();
  useAuthStore.setState(useAuthStore.getInitialState());
  useTerminalStore.setState(useTerminalStore.getInitialState());
  vi.restoreAllMocks();
  vi.clearAllMocks();
  vi.unstubAllGlobals();
});

describe("客户端异常上报", () => {
  it("去除查询、锚点、凭证、地址参数与超长内容", () => {
    expect(sanitizeErrorRoute("/watch?token=abc#sec")).toBe("/watch");
    expect(sanitizeErrorRoute("#sec")).toBe("/");
    expect(sanitizeErrorRoute(" ")).toBe("/");
    expect(sanitizeErrorRoute("/" + "x".repeat(200))).toHaveLength(160);
    const clean = sanitizeErrorText(
      '图表 Bearer secret eyJabc.abc.sig api_key=private token=hidden password=pass "access_token":"sensitive" ' +
      "https://example.org/hook/abc?query=unsafe", 300,
    );
    expect(clean).toContain("图表");
    expect(clean).not.toMatch(/Bearer|abc|secret|private|hidden|pass|sensitive|unsafe|eyJ/);
    expect(sanitizeErrorText("abcdefgh", 4)).toBe("abcd");
  });

  it("去除相对地址和独立的查询或锚点，保留中文说明和行号", () => {
    const clean = sanitizeErrorText(
      "加载失败？请重试 auth?code=sample#private，查看 main.js?invite=sample#private。" +
      " ?token=xyz#frag foo/bar?a=1#b #private at view.js:210", 300,
    );
    expect(clean).not.toMatch(/code=sample|invite=sample|#private|xyz|#frag|\?a=1|#b/);
    expect(clean.replace(/\s+/g, " ")).toBe("加载失败？请重试 auth，查看 main.js。 foo/bar at view.js:210");
  });

  it("查询值中的撇号不会提前结束脱敏，路径中的撇号保留", () => {
    const clean = sanitizeErrorText(
      "加载 user?name=o'connor&code=secret#private，检查 o'connor?code=secret#private " +
      "'auth?name=o'connor&code=secret#private' view.js:210", 300,
    );
    expect(clean).not.toMatch(/name=o|&code|secret|#private/);
    expect(clean).toContain("加载 user，检查 o'connor");
    expect(clean).toContain("view.js:210");
  });

  it("过滤浏览器噪声并保留有堆栈的脚本错误", () => {
    for (const message of ["ResizeObserver loop limit exceeded", "AbortError", "Script error.", "chrome-extension://abc"]) {
      expect(shouldIgnoreClientError(message)).toBe(true);
    }
    expect(shouldIgnoreClientError("Script error.", "at /chart.js:20")).toBe(false);
    expect(shouldIgnoreClientError("图表错误", "at moz-extension://abc")).toBe(true);
    expect(shouldIgnoreClientError("Uncaught Error: Extension context invalidated.")).toBe(true);
  });

  it("只在完整登录态发送，按脱敏路径、来源和消息前 80 字去重 60 秒", () => {
    const request = vi.spyOn(http, "request").mockResolvedValue({ accepted: true });
    const clock = vi.spyOn(Date, "now").mockReturnValue(1000);
    const payload = { message: "图".repeat(320), source: "window_error", route: "/chart?a=b", stackSummary: "a".repeat(720) } as const;
    reportClientError(payload);
    useAuthStore.setState({ accessToken: "unit" });
    reportClientError(payload);
    useAuthStore.setState({ accessToken: null, authUser: user });
    reportClientError(payload);
    expect(request).not.toHaveBeenCalled();
    login();
    reportClientError(payload);
    expect(request).toHaveBeenCalledWith("/telemetry/client-error", {
      method: "POST", token: "unit", skipAuthRefresh: true, body: expect.any(String), referrerPolicy: "no-referrer",
    });
    expect(JSON.parse(String(request.mock.calls[0][1]?.body))).toEqual({
      message: "图".repeat(300), route: "/chart", stack_summary: "a".repeat(600), source: "window_error",
    });
    clock.mockReturnValue(60_999);
    reportClientError({ ...payload, message: "图".repeat(80) + "变更", route: "/chart#sec" });
    expect(request).toHaveBeenCalledTimes(1);
    reportClientError({ ...payload, source: "error_boundary" });
    reportClientError({ ...payload, route: "/watch" });
    clock.mockReturnValue(61_000);
    reportClientError(payload);
    expect(request).toHaveBeenCalledTimes(4);
    useAuthStore.getState().setAuth({ ...user, user_id: "u2" }, "unit2");
    reportClientError(payload);
    expect(request).toHaveBeenCalledTimes(5);
  });

  it("上报失败不会重试或改变会话", async () => {
    login();
    const fetcher = vi.fn().mockRejectedValueOnce(new Error("离线"));
    for (const status of [401, 429, 503]) fetcher.mockResolvedValueOnce(new Response("{}", { status }));
    vi.stubGlobal("fetch", fetcher);
    for (const message of ["请求失败", "登录失效", "上报过多", "网络中断"]) {
      reportClientError({ message, source: "window_error" });
    }
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(fetcher).toHaveBeenCalledTimes(4);
    for (const [, options] of fetcher.mock.calls) expect(options.referrerPolicy).toBe("no-referrer");
    expect(useAuthStore.getState().accessToken).toBe("unit");
  });

  it("渲染异常显示恢复操作，重复捕获仅提交一次脱敏摘要", () => {
    login();
    const request = vi.spyOn(http, "request").mockResolvedValue({ accepted: true });
    const boundary = new ClientErrorBoundary({ children: <p>交易台</p> });
    expect(render(boundary.render())).toContain("交易台");
    const error = new Error("页面失效 token=hidden");
    error.stack = "at /chart.js?key=private";
    boundary.state = ClientErrorBoundary.getDerivedStateFromError();
    boundary.componentDidCatch(error, {});
    boundary.componentDidCatch(error, {});
    const html = render(boundary.render());
    expect(html).toContain("页面临时遇到异常");
    expect(html).toContain("返回看盘首页");
    expect(html).toContain("重新加载页面");
    expect(request).toHaveBeenCalledTimes(1);
    const body = String(request.mock.calls[0][1]?.body);
    expect(body).not.toMatch(/hidden|private/);
    expect(JSON.parse(body)).toMatchObject({ source: "error_boundary", route: "/trade", stack_summary: "at /chart.js" });
  });

  it("桥接全局事件，忽略扩展与取消请求，卸载后不再上报", () => {
    login();
    const request = vi.spyOn(http, "request").mockResolvedValue({ accepted: true });
    render(<ClientErrorListeners />);
    const cleanup = vi.mocked(useEffect).mock.calls.at(-1)![0]();
    const fire = (type: string, props: object) => window.dispatchEvent(Object.assign(new Event(type), props));
    fire("error", { filename: "chrome-extension://abc", message: "扩展异常" });
    fire("unhandledrejection", { reason: new DOMException("取消", "AbortError") });
    fire("error", { message: "脚本失败" });
    fire("unhandledrejection", { reason: new Error("异步失败") });
    if (cleanup) cleanup();
    fire("error", { message: "已卸载" });
    fire("unhandledrejection", { reason: "已卸载" });
    expect(request.mock.calls.map(([, options]) => JSON.parse(String(options?.body)).source))
      .toEqual(["window_error", "unhandled_rejection"]);
  });
});

type Control = {
  type?: string; children?: ReactNode; options?: readonly unknown[]; disabled?: boolean;
  onSubmit?: (event: { preventDefault: () => void }) => Promise<void>;
  onChange?: (event: unknown) => void; onClick?: () => Promise<void> | void;
};
function controls(children: ReactNode): ReactElement<Control>[] {
  return React.Children.toArray(children).flatMap((node): ReactElement<Control>[] =>
    React.isValidElement<Control>(node) ? [node, ...controls(node.props.children)] : []);
}

// Exercise handlers across actual React render passes in the project's Node test environment.
function form(...steps: Array<(elements: ReactElement<Control>[]) => void>) {
  let elements: ReactElement<Control>[] = [];
  function Probe() {
    const tree = OpsAlertForm({ config: overview.config, onSaved: vi.fn(), onTested: vi.fn() });
    elements = controls(tree);
    steps.shift()?.(elements);
    return tree;
  }
  render(<Probe />);
  return elements;
}
const save = (elements: ReactElement<Control>[]) =>
  elements.find((node) => node.type === "form")!.props.onSubmit!({ preventDefault: vi.fn() });
const button = (elements: ReactElement<Control>[], label: string) =>
  elements.find((node) => node.type === "button" && React.Children.toArray(node.props.children).includes(label))!.props;
const card = (element: ReactElement) => render(<QueryClientProvider client={client}>{element}</QueryClientProvider>);

describe("系统巡检与异常记录", () => {
  it("展示实时状态、阈值、上次告警和三种通知渠道", () => {
    client.setQueryData(["ops-alerts", 0], overview);
    const html = card(<OpsHealthAlertsCard />);
    for (const term of ["磁盘占用", "85%", "剩余 46.2 GB", "盘中停更", "13 分钟", "3 条", "行情采集中断",
      "加密推送地址", "已配置（https://example.org/…），留空保留原地址", "钉钉群机器人"]) expect(html).toContain(term);
    expect(html).toContain('data-variant="field"');
    expect(html).toContain('type="password"');
    expect(html.match(/text-gold/g)).toHaveLength(3);
    expect(form().find((node) => node.type === PrecisionSelect)?.props.options).toEqual([
      ["dingtalk", "钉钉群机器人"], ["feishu", "飞书群机器人"], ["generic", "通用加密推送地址"],
    ]);
  });

  it("缺少读数不伪造数值，未配置地址时禁用测试", () => {
    client.setQueryData(["ops-alerts", 0], {
      config: { ...overview.config, webhook_configured: false, webhook_preview: "" },
      runtime: { ...overview.runtime, disk_used_pct: null, disk_free_gb: null, last_alert_at: null, last_alert_title: "",
        intraday_freshness: { status: "closed", is_trading_session: false } },
    });
    const html = card(<OpsHealthAlertsCard />);
    expect(html).toContain("非交易时段");
    expect(html).toContain("暂无数据");
    expect(html).toContain("暂无告警");
    expect(html).toMatch(/<button type="button" disabled=""[^>]*>[^]*?发送测试通知/);
    expect(html).not.toMatch(/null|NaN|undefined|Infinity/);
  });

  it("空地址保留已有密文，明确清除与替换互斥", async () => {
    const update = vi.spyOn(adminApi, "updateOpsAlerts").mockResolvedValue(overview);
    const typeUrl = (value: string) => (elements: ReactElement<Control>[]) =>
      elements.find((node) => node.props.type === "password")!.props.onChange!({ target: { value } });
    const blank = form(typeUrl("  "));
    await save(blank);
    const initial = update.mock.calls[0][0];
    expect(initial).toMatchObject({ enabled: true, cooldown_minutes: 15, disk_threshold_pct: 85, stale_threshold_minutes: 10 });
    expect(initial).not.toHaveProperty("webhook_url");
    expect(initial).not.toHaveProperty("clear_webhook");
    const clear = form(typeUrl("https://example.org/new"), (elements) => button(elements, "清除已存地址").onClick!());
    expect(button(clear, "发送测试通知").disabled).toBe(true);
    await save(clear);
    expect(update.mock.calls[1][0]).toEqual({ ...initial, clear_webhook: true });
    await save(form(typeUrl(" https://example.org/new ")));
    expect(update.mock.calls[2][0]).toEqual({ ...initial, webhook_url: "https://example.org/new" });
  });

  it("根据发送结果提示成功与失败，不回显响应原文", async () => {
    const test = vi.spyOn(adminApi, "testOpsAlerts")
      .mockResolvedValueOnce({ ok: true, status_code: 200, message: "" })
      .mockResolvedValueOnce({ ok: false, status_code: 400, message: "private" })
      .mockRejectedValueOnce(new Error("private"));
    for (const tone of ["success", "warn", "warn"]) {
      await button(form(), "发送测试通知").onClick!();
      expect(useTerminalStore.getState().pushToast).toHaveBeenLastCalledWith({
        tone, title: expect.stringMatching(/^测试通知/),
      });
    }
    expect(test).toHaveBeenCalledTimes(3);
  });

  it("区分空列表、三种来源、设备及可展开的脱敏摘要", () => {
    client.setQueryData(["ops-client-errors", 0], { total_24h: 0, items: [] });
    expect(card(<OpsClientErrorsCard />)).toContain("近 24 小时暂无页面异常记录");
    client.setQueryData(["ops-client-errors", 0], { total_24h: 3, items: [item,
      { ...item, event_id: "err2", source: "error_boundary", stack_summary: "" },
      { ...item, event_id: "err3", source: "unhandled_rejection", message: "JSON 异常", stack_summary: " " },
    ] });
    const html = card(<OpsClientErrorsCard />);
    for (const term of ["近 24 小时 3 条", "脚本异常", "页面异常", "异步异常", "/trade", "图表异常", "盘手", "手机", "/chart.js"]) {
      expect(html).toContain(term);
    }
    expect(html.match(/<details/g)).toHaveLength(1);
    expect(html).not.toMatch(/hidden|private|secret|JSON/);
  });

  it("管理员请求沿用会话与约定路径、方法及默认条数", async () => {
    login();
    const fetcher = vi.fn().mockImplementation(async () => Response.json({}));
    vi.stubGlobal("fetch", fetcher);
    await adminApi.getOpsAlerts();
    await adminApi.updateOpsAlerts({ clear_webhook: true });
    await adminApi.testOpsAlerts();
    await adminApi.getClientErrors();
    await adminApi.getClientErrors(10);
    expect(fetcher.mock.calls.map(([url, options]) => [url.split("/admin/ops/")[1], options.method ?? "GET"])).toEqual([
      ["alerts", "GET"], ["alerts", "PUT"], ["alerts/test", "POST"], ["client-errors?limit=30", "GET"],
      ["client-errors?limit=10", "GET"],
    ]);
    expect(fetcher.mock.calls[1][1].body).toBe('{"clear_webhook":true}');
    for (const [, options] of fetcher.mock.calls) expect(options.headers.Authorization).toBe("Bearer unit");
  });
});
