import React, { type ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { useAuthStore } from "@/stores/useAuthStore";
import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import * as api from "@/lib/adminLlmApi";
import { AdminLlmHubCard } from "../AdminLlmHubCard";
import { AdminLlmProfileDialog } from "../AdminLlmProfileDialog";
import { AdminLlmRoutingPanel } from "../AdminLlmRoutingPanel";
import { checkConnection, hasKey, move, newProfile, removeProfile, savePayload, upsertProfile, type Draft, type Profile } from "../adminLlmDraft";
import { presets } from "../adminLlmPresets";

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
  profiles: [first, second], scene_bindings: { fast: "first", reasoning: "second", brief: "" },
  fallback_order: ["first", "second"], engine_mode: "大模型", llm_configured: true, presets,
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
  expect(dialog.html).toContain("Google Gemini");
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
    ok: true, protocol: "openai", model: "small", latency_ms: 380, status_code: 200,
    error_code: "", message_cn: "连通正常", reply_preview: "OK",
  });
  const { calls } = render(<AdminLlmHubCard />);
  const button = calls.find(([tag, , text]) => tag === "button" && text === "一键测通")![1] as { onClick: () => void };
  button.onClick();
  expect(test.mock.calls[0][0].profile_id).toBe("first");
  expect(test.mock.calls[0][0]).not.toHaveProperty("api_key");
  const result = await checkConnection({ ...first, api_key: "draft-key" });
  expect(result.text).toBe("连通正常 · 380ms");
  expect(test.mock.lastCall?.[0]).toMatchObject({ api_key: "draft-key" });
  test.mockRejectedValueOnce(new Error("sensitive"));
  expect((await checkConnection(first)).text).not.toContain("sensitive");
});
