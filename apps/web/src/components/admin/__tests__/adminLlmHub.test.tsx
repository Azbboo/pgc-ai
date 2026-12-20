import React, { type ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { ApiError } from "@/lib/httpClient";
import { useAuthStore } from "@/stores/useAuthStore";
import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import * as api from "@/lib/adminLlmApi";
import { AdminLlmHubCard } from "../AdminLlmHubCard";
import { AdminLlmProfileDialog } from "../AdminLlmProfileDialog";
import { AdminLlmRoutingPanel } from "../AdminLlmRoutingPanel";
import { checkConnection, currentResult, hasConflict, hasKey, move, newProfile, removeProfile, savePayload, upsertProfile, type Draft, type Profile } from "../adminLlmDraft";
import { presets } from "../adminLlmPresets";

// Let the static renderer exercise state transitions without a DOM dependency.
vi.mock("react", async (original) => {
  const react = await original<typeof import("react") & { default: typeof React }>();
  return { ...react, useState: (initial: unknown) => react.default.useState(initial) };
});

vi.mock("@/components/shared/ControlledDialog", () => {
  const slot = ({ children }: { children?: ReactNode }) => children ?? null;
  return { Root: slot, Portal: slot, Overlay: slot, Content: slot, Title: slot, Description: slot, Close: slot };
});

const first: Profile = {
  id: "first", display_name: "快速研判", model: "small", protocol: "openai", enabled: true,
  has_api_key: true, base_url: "https://example.invalid/v1",
};
const second: Profile = { ...first, id: "second", display_name: "深度研判", model: "pro", protocol: "gemini" };
const initial: Draft = {
  version: 3, profiles: [first, second], scene_bindings: { fast: "first", reasoning: "second", brief: "" },
  fallback_order: ["first", "second"], engine_mode: "大模型", llm_configured: true, presets: [],
};

let cache: QueryClient;
beforeEach(() => {
  vi.stubGlobal("React", React);
  vi.spyOn(React, "useSyncExternalStore").mockImplementation((_, read) => read());
  useAuthStore.getState().setAuth({ username: "user", user_id: "a", display_name: "甲", role: "admin" }, "local");
  cache = new QueryClient();
  cache.setQueryData(["admin-llm-hub", "a", useAuthStore.getState().generation], initial);
});

afterEach(() => {
  cache.clear();
  useAuthStore.getState().clearAuth();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function render(node: ReactNode) {
  const spy = vi.spyOn(React, "createElement");
  spy.mockClear();
  const html = renderToStaticMarkup(<QueryClientProvider client={cache}>{node}</QueryClientProvider>);
  expect(html).not.toMatch(/<select\b|<button\b(?:(?!<\/button>)[\s\S])*<button|api\.deepseek|API|JSON|DuckDB|Redis|JWT|WebSocket|Polygon|Massive|OPRA|MeoZ|Tavily|Bocha|工程|VWAP|VBP|SOP|VCP/i);
  return { html, calls: spy.mock.calls };
}

it("只显示脱敏状态，预设地址不出现在初始表单或列表中", () => {
  const { html } = render(<AdminLlmHubCard />);
  expect(html).toMatch(/研究模型与多协议路由.*新增模型.*快速研判.*已配置密钥.*一键测通.*深度研判.*备援容灾顺序.*保存全部配置/);
  expect(html).not.toContain(first.base_url);
  const dialog = render(<AdminLlmProfileDialog profile={newProfile()} editing={false} close={vi.fn()} accept={vi.fn()} />);
  expect(dialog.html).toContain("https://llm.example.com/v1");
  expect(dialog.html).toContain('type="password"');
  expect(dialog.html).toContain("new-password");
  expect(dialog.html).toContain("Gemini 预设");
  for (const preset of presets) if (preset.base_url) expect(dialog.html).not.toContain(preset.base_url);
});

it("新增、编辑、启停、排序、删除后清理绑定，留空保留密钥且仅显式清空才发送空串", () => {
  const draft = upsertProfile(initial, { ...newProfile(), display_name: "备援", api_key: "local-only" });
  expect(draft.profiles).toHaveLength(3);
  expect(hasKey(draft.profiles[2])).toBe(true);
  const updated = upsertProfile(draft, { ...first, display_name: "改名", enabled: false });
  expect(updated.profiles[0].enabled).toBe(false);
  const ordered = { ...updated, profiles: move(updated.profiles, 0, 1) };
  const payload = savePayload(ordered);
  expect(payload.expected_version).toBe(3);
  expect(payload.profiles[1]).toMatchObject({ display_name: "改名", sort_order: 1 });
  expect(payload.profiles[1]).not.toHaveProperty("api_key");
  expect(payload.profiles[1]).not.toHaveProperty("has_api_key");
  const cleared = upsertProfile(ordered, { ...second, api_key: "" });
  expect(savePayload(cleared).profiles[0].api_key).toBe("");
  expect(hasKey(cleared.profiles[0])).toBe(false);
  const deleted = removeProfile(cleared, "first");
  expect(deleted.scene_bindings).toMatchObject({ fast: "", reasoning: "second" });
  expect(deleted.fallback_order).toEqual(["second"]);
  expect(deleted.profiles.map((p) => p.id)).not.toContain("first");
});

it("点击表单确认时保留空密钥，勾选清空后再确认发送清空标记", () => {
  const accept = vi.fn();
  const { calls } = render(<AdminLlmProfileDialog profile={first} editing close={vi.fn()} accept={accept} />);
  const submit = calls.find(([tag]) => tag === "form")?.[1] as { onSubmit: (e: { preventDefault: () => void }) => void };
  submit.onSubmit({ preventDefault: vi.fn() });
  expect(accept.mock.calls[0][0].api_key).toBeUndefined();
  const cleared = render(<AdminLlmProfileDialog profile={{ ...first, api_key: "" }} editing close={vi.fn()} accept={accept} />);
  const clearedForm = cleared.calls.find(([tag]) => tag === "form")?.[1] as typeof submit;
  clearedForm.onSubmit({ preventDefault: vi.fn() });
  expect(accept.mock.calls[1][0].api_key).toBe("");
});

it("场景选择和备援上下移、移除、添加触发对应改动", () => {
  const update = vi.fn();
  let { calls } = render(<AdminLlmRoutingPanel draft={initial} update={update} />);
  type Control = { "aria-label"?: string; onChange: (id: string) => void; onClick: () => void };
  function control(label: string) {
    const call = calls.find(([tag, props]) => (tag === "button" || Object.is(tag, PrecisionSelect)) &&
      (props as Control)?.["aria-label"] === label);
    expect(call).toBeTruthy();
    return call![1] as Control;
  }
  control("每日战报与复盘").onChange("second");
  expect(update.mock.lastCall?.[0].scene_bindings.brief).toBe("second");
  control("上移备援模型深度研判").onClick();
  expect(update.mock.lastCall?.[0].fallback_order).toEqual(["second", "first"]);
  control("移除备援模型快速研判").onClick();
  expect(update.mock.lastCall?.[0].fallback_order).toEqual(["second"]);
  calls = render(<AdminLlmRoutingPanel draft={update.mock.lastCall?.[0]} update={update} />).calls;
  control("添加备援模型").onChange("first");
  expect(update.mock.lastCall?.[0].fallback_order).toEqual(["second", "first"]);
});

it("列表测通复用已存档案，草稿使用新密钥且不回显异常", async () => {
  const test = vi.spyOn(api, "testLlmConnection").mockResolvedValue({
    version: 3, ok: true, protocol: "openai", model: "small", latency_ms: 380, status_code: 200,
    error_code: "", message_cn: "连通正常", reply_preview: "OK",
  });
  const { calls } = render(<AdminLlmHubCard />);
  const button = calls.find(([tag, , text]) => tag === "button" && text === "一键测通")![1] as { onClick: () => void };
  button.onClick();
  expect(test.mock.calls[0][0]).toMatchObject({ profile_id: "first", expected_version: 3 });
  expect(test.mock.calls[0][0]).not.toHaveProperty("api_key");
  const result = await checkConnection({ ...first, api_key: "draft-key" });
  expect(result.text).toBe("连通正常 · 380ms");
  expect(test.mock.lastCall?.[0]).toMatchObject({ api_key: "draft-key" });
  expect(test.mock.lastCall?.[0]).not.toHaveProperty("expected_version");
  expect(test.mock.lastCall?.[0]).not.toHaveProperty("profile_id");
  test.mockRejectedValueOnce(new Error("sensitive"));
  expect((await checkConnection(first)).text).not.toContain("sensitive");
});

it("列表按档案版本测通，冲突时刷新且丢弃过期成功结果", async () => {
  const refresh = vi.spyOn(cache, "invalidateQueries");
  const test = vi.spyOn(api, "testLlmConnection").mockRejectedValue(new ApiError("版本已更新", 409));
  const { calls } = render(<AdminLlmHubCard />);
  const button = calls.find(([tag, , text]) => tag === "button" && text === "一键测通")![1] as { onClick: () => void };
  button.onClick();
  await vi.waitFor(() => expect(refresh).toHaveBeenCalledWith({ queryKey: ["admin-llm-hub"] }));
  expect(test.mock.calls[0][0]).toMatchObject({ profile_id: "first", expected_version: 3 });
  const stale = await checkConnection(first, 3);
  expect(stale).toMatchObject({ conflict: true, ok: false });
  expect(stale.text).toContain("请先加载最新配置");
  test.mockResolvedValueOnce({
    version: 2, ok: true, protocol: "openai", model: "small", latency_ms: 34, status_code: 200,
    error_code: "", message_cn: "连通正常", reply_preview: "OK",
  });
  expect(await checkConnection(first, 3)).toEqual(stale);
});

it("编辑框使用已存密钥测通时也会核验版本并通知刷新", async () => {
  const onVersionConflict = vi.fn();
  const test = vi.spyOn(api, "testLlmConnection").mockRejectedValue(new ApiError("版本已更新", 409));
  const { calls } = render(<AdminLlmProfileDialog profile={first} editing version={3}
    onVersionConflict={onVersionConflict} close={vi.fn()} accept={vi.fn()} />);
  const button = calls.find(([tag, , text]) => tag === "button" && text === "一键测通")![1] as { onClick: () => void };
  button.onClick();
  await vi.waitFor(() => expect(onVersionConflict).toHaveBeenCalledOnce());
  expect(test.mock.calls[0][0]).toMatchObject({ profile_id: "first", expected_version: 3 });
});

it("另一页签保存新版本后保留原稿、阻止覆盖，加载最新配置才清除旧稿", async () => {
  const old = upsertProfile(initial, { ...first, display_name: "本地未保存" });
  const latest = { ...initial, version: 4, profiles: [...initial.profiles, { ...first, id: "third", display_name: "其他窗口新增" }] };
  expect(hasConflict(old, initial)).toBe(false);
  expect(hasConflict(old, latest)).toBe(true);
  const put = vi.spyOn(api, "updateLlmHub").mockRejectedValue(new ApiError("版本冲突", 409));
  const get = vi.spyOn(api, "getLlmHub").mockResolvedValue(latest);
  const setDraft = vi.fn();
  const useState = React.useState;
  const state = vi.spyOn(React, "useState");
  function editor() {
    let injected = false;
    state.mockImplementation((value?: unknown) => {
      if (!injected && value === undefined) {
        injected = true;
        return [old, setDraft];
      }
      return useState(value);
    });
    const { html, calls } = render(<AdminLlmHubCard />);
    function button(label: string) {
      return calls.find(([tag, , ...children]) => tag === "button" && children.includes(label))?.[1] as {
        disabled: boolean; onClick: () => void;
      };
    }
    return { html, button };
  }
  const before = editor();
  expect(before.html).toContain("本地未保存");
  before.button("保存全部配置").onClick();
  await vi.waitFor(() => expect(get).toHaveBeenCalled());
  expect(put.mock.calls[0][0].expected_version).toBe(3);
  expect(setDraft).not.toHaveBeenCalled();
  const conflict = editor();
  expect(conflict.html).toContain("本地未保存");
  expect(conflict.html).toContain("另一窗口已更新模型配置");
  expect(conflict.button("保存全部配置").disabled).toBe(true);
  conflict.button("保存全部配置").onClick();
  expect(put).toHaveBeenCalledTimes(1);
  conflict.button("加载最新配置").onClick();
  await vi.waitFor(() => expect(setDraft).toHaveBeenCalledWith(undefined));
  state.mockRestore();
  expect(render(<AdminLlmHubCard />).html).toContain("其他窗口新增");
});

it("测通结果仅属于测试时的版本、密钥和模型", async () => {
  vi.spyOn(api, "testLlmConnection").mockResolvedValue({
    version: 3, ok: true, protocol: "openai", model: "small", latency_ms: 43, status_code: 200,
    error_code: "", message_cn: "连通正常", reply_preview: "OK",
  });
  const result = await checkConnection(first, initial.version);
  expect(currentResult(first, 3, result)?.text).toContain("连通正常");
  expect(currentResult(first, 4, result)).toBeUndefined();
  for (const patch of [{ has_api_key: false }, { model: "large" }, { api_key: "" }, { api_key: "replacement" },
    { base_url: "https://other.invalid" }, { protocol: "gemini" as const }]) {
    expect(currentResult({ ...first, ...patch }, 3, result)).toBeUndefined();
  }
});

it.each(presets)("点击 $presetLabel 后只展示业务别称，内置地址可主动展开编辑", (preset) => {
  const row = newProfile();
  const setRow = vi.fn();
  const useState = React.useState;
  const state = vi.spyOn(React, "useState").mockImplementation((value?: unknown) =>
    value === row ? [row, setRow] : useState(value));
  const form = (profile: Profile) => <AdminLlmProfileDialog profile={profile} editing={false} close={vi.fn()} accept={vi.fn()} />;
  const { calls } = render(form(row));
  const choose = calls.find(([tag, , text]) => tag === "button" && text === preset.presetLabel)![1] as { onClick: () => void };
  choose.onClick();
  const picked = setRow.mock.calls[0][0] as Profile;
  expect(picked.display_name).toBe(preset.defaultDisplayName);
  expect(savePayload(upsertProfile(initial, picked)).profiles[2].display_name).toBe(preset.defaultDisplayName);
  state.mockRestore();
  const selected = render(form(picked));
  if (preset.base_url.startsWith("https://")) {
    expect(selected.html).toContain("已选用内置默认地址");
    expect(selected.html).not.toContain(preset.base_url);
    expect(selected.html).not.toContain('type="url"');
    expect(selected.html).toContain("自定义地址");
    expect(render(form({ ...picked, base_url: "https://proxy.invalid/v1" })).html).toContain("https://proxy.invalid/v1");
  } else {
    expect(selected.html).toContain('type="url"');
  }
});

it("内置地址主动展开后支持改用代理并拒绝带查询参数的地址", () => {
  const preset = presets[0];
  const row = { ...first, base_url: preset.base_url };
  const accept = vi.fn();
  const setRow = vi.fn();
  const useState = React.useState;
  let expanded = false;
  vi.spyOn(React, "useState").mockImplementation((value?: unknown) => {
    if (value === row) return [row, setRow];
    if (value === false) return [expanded, (v: unknown) => { expanded = v === true; }];
    return useState(value);
  });
  const dialog = (profile: Profile) => <AdminLlmProfileDialog profile={profile} editing close={vi.fn()} accept={accept} />;
  const button = render(dialog(row)).calls.find(([tag, , text]) => tag === "button" && text === "自定义地址");
  (button![1] as { onClick: () => void }).onClick();
  expect(expanded).toBe(true);
  // The administrator explicitly expanded the address for editing.
  const spy = vi.mocked(React.createElement);
  spy.mockClear();
  renderToStaticMarkup(dialog(row));
  const url = spy.mock.calls.find(([tag, props]) => tag === "input" && (props as {type?:string})?.type === "url");
  const input = url![1] as { onChange: (e: { target: { value: string } }) => void };
  vi.restoreAllMocks();
  function submit(value: string) {
    input.onChange({ target: { value } });
    const changed = setRow.mock.lastCall![0] as Profile;
    const form = render(dialog(changed)).calls.find(([tag]) => tag === "form");
    (form![1] as { onSubmit: (e: { preventDefault: () => void }) => void }).onSubmit({ preventDefault: vi.fn() });
  }
  submit("https://proxy.invalid/v1?x=1");
  expect(accept).not.toHaveBeenCalled();
  submit("https://proxy.invalid/v1");
  expect(accept.mock.calls[0][0].base_url).toBe("https://proxy.invalid/v1");
});
