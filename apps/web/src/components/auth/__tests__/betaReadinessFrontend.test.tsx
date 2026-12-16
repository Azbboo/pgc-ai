import React, { type FormEvent } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useUsMarketAccess } from "@/hooks/usePublicConfig";
import { checkSocketPasswordRequirement, request } from "@/lib/httpClient";
import { openBarrageSymbol } from "@/lib/barrageNavigation";
import { useAuthStore, useRealtimeTickStore, useTerminalStore } from "@/stores/useTerminalStore";
import { FeedFreshnessIndicator } from "@/components/layout/FeedFreshnessIndicator";
import { TerminalShell } from "@/components/layout/TerminalShell";
import { TopWorkstationBar } from "@/components/layout/TopWorkstationBar";
import { adminRequest } from "@/lib/adminApi";
import { consumeSsePost } from "@/lib/tradingAgentApi";
import { changeSessionPassword } from "@/components/account/SecurityDevicesTab";
import { AccountShell } from "@/components/account/AccountShell";
import { AuthFormFields, type AuthFormFieldsProps } from "../AuthFormFields";
import { PasswordChangeGate } from "../PrivateWorkspaceGate";

const route = vi.hoisted(() => ({ pathname: "/", search: "" }));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn() }),
  usePathname: () => route.pathname,
  useSearchParams: () => new URLSearchParams(route.search),
}));
vi.mock("next/dynamic", () => ({ default: () => () => null }));

let client: QueryClient;
const user = { user_id: "member", username: "desk", display_name: "交易员", role: "trader" };
const auth = useAuthStore.getState;
const desk = useTerminalStore.getState;
const render = (node: React.ReactNode) =>
  renderToStaticMarkup(<QueryClientProvider client={client}>{node}</QueryClientProvider>);

beforeEach(() => {
  vi.stubGlobal("React", React);
  vi.spyOn(React, "useSyncExternalStore").mockImplementation((_, get) => get());
  client = new QueryClient();
  route.pathname = "/";
  route.search = "";
  useTerminalStore.setState(useTerminalStore.getInitialState());
  useRealtimeTickStore.setState({ streamMode: "LIVE", sessionLabel: "休市", wsConnected: false });
  auth().setAuth(user, "current");
});
afterEach(() => {
  client.clear();
  auth().clearAuth();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("美股工作台可见性", () => {
  it.each([
    ["trader", false, false],
    ["trader", true, true],
    ["admin", false, true],
  ] as const)("%s 开放设置 %s", (role, enabled, expected) => {
    auth().setAuth({ ...user, role }, "current");
    client.setQueryData(["public-config"], { us_market_enabled: enabled });
    function Access() {
      const access = useUsMarketAccess();
      expect(access).toEqual({ usMarketEnabled: enabled, canAccessUsMarket: expected, isLoading: false });
      return <TopWorkstationBar date={{ day: null, index: 0, endReview: vi.fn() }} />;
    }
    expect(render(<Access />).includes("全局市场切换")).toBe(expected);
    route.pathname = "/us/options";
    useTerminalStore.setState({ marketMode: "US", activeView: "us_options" });
    const html = render(<TerminalShell>期权报价</TerminalShell>);
    expect(html.includes("美股与期权工作台灰度准备中")).toBe(!expected);
    expect(html.includes("返回 A 股看盘台")).toBe(!expected);
  });

  it("加载配置时不闪现灰度卡片或交易页面", () => {
    route.pathname = "/us/flow";
    const html = render(<TerminalShell>期权报价</TerminalShell>);
    expect(html).not.toMatch(/灰度准备中|期权报价/);
  });

  it("未开放时美股弹幕只提示，不切换市场或打开快览", () => {
    openBarrageSymbol({ symbol: "AMD", name: "超威", market: "US" },
      { routeView: "watch", marketMode: "CN_A", canAccessUsMarket: false });
    expect(desk()).toMatchObject({ marketMode: "CN_A", activeView: "watch", quickViewSymbol: null });
    expect(desk().toasts.at(-1)?.title).toBe("美股工作台灰度准备中");
  });
});

describe("账号和条款", () => {
  const fields: AuthFormFieldsProps = {
    mode: "register", registrationClosed: false, showInviteInput: false, busy: false, cooldownSec: 0,
    username: "", displayName: "", password: "", inviteCode: "", rememberUsername: false,
    showPwd: false, unameStatus: "idle", unameHint: "",
    pwdStrength: { score: 0, label: "", barClass: "", textClass: "", hint: "" },
    onUsernameChange: vi.fn(), onDisplayNameChange: vi.fn(), onPasswordChange: vi.fn(),
    onInviteCodeChange: vi.fn(), onRememberUsernameChange: vi.fn(), onToggleShowPwd: vi.fn(), onSubmit: vi.fn(),
  };

  it("登录帮助只在登录时展示，注册需同意两份说明", () => {
    const login = render(<AuthFormFields {...fields} mode="login" />);
    expect(login).toContain("忘记密码？请联系内测管理员重置");
    expect(login).not.toContain("pgc-consent");
    const register = render(<AuthFormFields {...fields} />);
    expect(register).not.toContain("忘记密码");
    expect(register).toMatch(/id="pgc-consent"[^>]*required/);
    for (const path of ["/terms", "/privacy"]) {
      const link = register.match(new RegExp('<a [^>]*href="' + path + '"[^>]*>'))?.[0];
      expect(link).toContain('target="_blank"');
      expect(link).toContain('rel="noopener noreferrer"');
    }
  });

  it("执行未勾选的提交处理，拦截请求并在同一表单提示", () => {
    const preventDefault = vi.fn();
    let submitted = false;
    function Probe() {
      const form = AuthFormFields(fields);
      if (!submitted) {
        submitted = true;
        form.props.onSubmit({ preventDefault, currentTarget: { querySelector: () => null } } as unknown as FormEvent);
      }
      return form;
    }
    expect(render(<Probe />)).toContain("请先阅读并勾选同意服务条款与隐私说明");
    expect(preventDefault).toHaveBeenCalledOnce();
    expect(fields.onSubmit).not.toHaveBeenCalled();
  });

  const denied = () => Response.json({
    detail: { reason: "PASSWORD_CHANGE_REQUIRED", message: "请先修改初始密码后再继续使用。" },
  }, { status: 403 });

  it("改密要求保留身份、错误原因和会话，工作台暂停挂载", async () => {
    const fetcher = vi.fn(async () => denied());
    vi.stubGlobal("fetch", fetcher);
    await expect(request("/watchlist")).rejects.toMatchObject({
      status: 403, reason: "PASSWORD_CHANGE_REQUIRED", message: "请先修改初始密码后再继续使用。",
    });
    expect(fetcher).toHaveBeenCalledOnce();
    expect(auth()).toMatchObject({ accessToken: "current", authUser: { ...user, must_change_password: true } });
    expect(render(<PasswordChangeGate>受保护内容</PasswordChangeGate>)).not.toContain("受保护内容");
    route.pathname = "/account";
    const html = render(<PasswordChangeGate><AccountShell /></PasswordChangeGate>);
    expect(html).toContain("首次登录或密码已重置，请先修改密码后再进入看盘工作台。");
    expect(html).toContain("更新密码");
    expect(html).not.toMatch(/会员与兑换码|活跃登录设备与会话|保存资料/);
  });

  it("重新续期后的改密要求仍生效，其他无权访问错误不触发改密", async () => {
    vi.stubGlobal("fetch", vi.fn()
      .mockResolvedValueOnce(Response.json({ detail: { reason: "DENIED" } }, { status: 403 }))
      .mockResolvedValueOnce(new Response(null, { status: 401 }))
      .mockResolvedValueOnce(Response.json({ user, access_token: "fresh" }))
      .mockResolvedValueOnce(denied()));
    await expect(request("/admin")).rejects.toMatchObject({ reason: "DENIED" });
    expect(auth().authUser?.must_change_password).toBeFalsy();
    await expect(request("/watchlist")).rejects.toMatchObject({ reason: "PASSWORD_CHANGE_REQUIRED" });
    expect(auth()).toMatchObject({ accessToken: "fresh", authUser: { must_change_password: true } });
  });

  it("管理员请求与流式回答同样传递改密要求", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => denied()));
    for (const send of [
      () => adminRequest("/admin/settings"),
      () => consumeSsePost("/agents/stream", {}, "current", vi.fn()),
    ]) {
      auth().setAuth({ ...user, role: "admin" }, "current");
      await expect(send()).rejects.toMatchObject({ status: 403, code: "PASSWORD_CHANGE_REQUIRED" });
      expect(auth()).toMatchObject({ accessToken: "current", authUser: { must_change_password: true } });
    }
  });

  it.each(["previous", " previous "])("复用当前密码时提示并保留改密限制（%s）", async (password) => {
    auth().setAuth({ ...user, must_change_password: true }, "current");
    const fetcher = vi.fn();
    vi.stubGlobal("fetch", fetcher);
    expect(await changeSessionPassword("current", "previous", password)).toBe(false);
    expect(fetcher).not.toHaveBeenCalled();
    expect(desk().toasts.at(-1)?.title).toBe("新密码不能与当前密码相同");
    expect(auth()).toMatchObject({ accessToken: "current", authUser: { must_change_password: true } });
  });

  it("改密时同账号自动续期后应用新凭据，立即解除限制", async () => {
    const pending = { ...user, must_change_password: true };
    auth().setAuth(pending, "current");
    const fetcher = vi.fn()
      .mockResolvedValueOnce(new Response(null, { status: 401 }))
      .mockResolvedValueOnce(Response.json({ user: pending, access_token: "renewed" }))
      .mockResolvedValueOnce(Response.json({ access_token: "changed" }));
    vi.stubGlobal("fetch", fetcher);
    expect(await changeSessionPassword("current", "previous", "replacement")).toBe(true);
    expect(fetcher).toHaveBeenCalledTimes(3);
    expect(auth()).toMatchObject({ accessToken: "changed", authUser: { must_change_password: false } });
    expect(render(<PasswordChangeGate>看盘工作台</PasswordChangeGate>)).toContain("看盘工作台");
  });

  it("切换账号后丢弃前一账号的改密结果", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Response.json({ access_token: "changed" })));
    const task = changeSessionPassword("current", "previous", "replacement");
    auth().setAuth({ ...user, user_id: "other", must_change_password: true }, "other-token");
    await expect(task).rejects.toMatchObject({ status: 409 });
    expect(auth()).toMatchObject({ accessToken: "other-token", authUser: { must_change_password: true } });
  });

  it("改密前发出的旧请求不可重新锁定已更新的会话", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => denied()));
    const stale = request("/watchlist");
    auth().setAuth({ ...user, must_change_password: false }, "changed");
    await expect(stale).rejects.toMatchObject({ status: 403 });
    expect(auth().authUser?.must_change_password).toBe(false);
  });

  it("收到连接策略关闭时先核验当前用户", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Response.json({ user: { ...user, must_change_password: true } })));
    await checkSocketPasswordRequirement();
    expect(auth().authUser?.must_change_password).toBe(true);
  });
});

describe("仅在盘中停更时警示", () => {
  it.each([
    ["stale", true, 310, "行情停更 5分"],
    ["stale", true, 59, "行情暂未更新"],
    ["stale", true, null, "行情暂未更新"],
    ["stale", false, 310, "休市"],
    ["closed", false, 310, "休市"],
    ["live", true, 0, "休市"],
  ] as const)("%s 交易时段 %s 间隔 %s", (status, session, seconds, expected) => {
    client.setQueryData(["system-health"], {
      intraday_freshness: { status, is_trading_session: session, stale_seconds: seconds },
    });
    const html = render(<FeedFreshnessIndicator />);
    expect(html).toContain(expected);
    expect(html.includes("点击重新检测")).toBe(expected !== "休市");
    expect(render(<FeedFreshnessIndicator discoveryDay="2026-12-11" />)).toBe("");
  });

  it("无健康状态不误报，保留静默模式", () => {
    useRealtimeTickStore.setState({ streamMode: "REVIEW" });
    expect(render(<FeedFreshnessIndicator />)).toContain("静默模式");
    useTerminalStore.setState({ marketMode: "US" });
    expect(render(<FeedFreshnessIndicator />)).toBe("");
  });
});
