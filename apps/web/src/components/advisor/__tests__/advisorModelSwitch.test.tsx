import React from "react";
import { expect, it, vi } from "vitest";
import { client, info, user, view } from "./advisorFixtures";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { SettingsModal } from "@/components/modals/SettingsModal";
import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { canReference } from "@/lib/researchSource";
import { AdvisorControlStrip } from "../AdvisorControlStrip";
import { AdvisorFallbackNotice } from "../AdvisorFallbackNotice";
import { advisorPatch } from "../advisorTypes";
import { normalizeChatModel, useChatModels } from "../useChatModels";

const models = [{ id: "pro", label: "深度旗舰", scenes: ["深度会诊"], is_default: false }];
const notice = "原选「深度旗舰」响应超时，已自动切换至备援模型「极速备援」。";

it("自动路由与场景选项可以在聊天控制条随时切换", () => {
  const change = vi.fn();
  const { html } = view(<AdvisorControlStrip authenticated lens="balanced" onLens={vi.fn()}
    deepConsult={false} onDeep={vi.fn()} modelOptions={models} onModelChange={change} />);
  expect(html).toContain("自动路由");
  expect(html).toContain('data-size="xs"');
  const call = vi.mocked(React.createElement).mock.calls.find(([tag]) => Object.is(tag, PrecisionSelect));
  const props = call![1] as { onChange: (id: string) => void; options: unknown[] };
  expect(props.options).toEqual([
    { value: "auto", label: "自动路由", hint: "按场景" },
    { value: "pro", label: "深度旗舰", hint: "深度会诊" },
  ]);
  props.onChange("pro");
  expect(change).toHaveBeenCalledWith("pro");
});

it("目录返回后归一化失效偏好，加载期间不丢失选择，切换账户时清空偏好", () => {
  expect(normalizeChatModel("pro")).toBe("pro");
  expect(normalizeChatModel("pro", models)).toBe("pro");
  expect(normalizeChatModel("removed", models)).toBe("auto");
  expect(normalizeChatModel("pro", [])).toBe("auto");
  useTerminalStore.getState().setPreferredChatModel("removed");
  client.setQueryData(["chat-models", user.user_id, useAuthStore.getState().generation], { models });
  function Model() {
    return <span>{useChatModels().modelId}</span>;
  }
  expect(view(<Model />).html).toBe("<span>auto</span>");
  useTerminalStore.getState().setPreferredChatModel("pro");
  expect(view(<Model />).html).toBe("<span>pro</span>");
  useAuthStore.getState().clearAuth();
  expect(useTerminalStore.getState().preferredChatModel).toBe("auto");
});

it.each(["done", "meta"])("从 %s 保留备援说明和实际模型，成功回答可以引用", (event) => {
  const state = advisorPatch({}, event, {
    profile_id: "backup", model_label: "极速备援", fallback_used: true,
    fallback_from_label: "深度旗舰", fallback_reason_cn: "响应超时", fallback_notice: notice,
  });
  expect(state).toMatchObject({ modelProfileId: "backup", modelLabel: "极速备援", fallbackUsed: true,
    fallbackFromLabel: "深度旗舰", fallbackReasonCn: "响应超时", fallbackNotice: notice });
  const { html } = view(<AdvisorFallbackNotice state={state} />);
  expect(html).toContain('role="status"');
  expect(html).toContain(notice);
  expect(canReference({ ...state, engineMode: "大模型交易参谋" })).toBe(true);
  expect(canReference({ ...state, engineMode: "大模型" })).toBe(true);
  expect(view(<AdvisorFallbackNotice state={{ ...state, degraded: info }} />).html).toBe("");
  expect(view(<AdvisorFallbackNotice state={{ ...state, fallbackUsed: false }} />).html).toBe("");
});

it.each([["admin", false, true], ["trader", false, false], ["admin", true, false]] as const)(
  "设置入口按角色和身份隐藏偏好控制 %s %s", (role, hidden, visible) => {
    useAuthStore.getState().setAuth({ ...user, role }, "local");
    useTerminalStore.setState({ settingsModalOpen: true, hideIdentity: hidden });
    view(<SettingsModal />);
    const link = vi.mocked(React.createElement).mock.calls.find(([, props]) =>
      (props as { href?: string })?.href === "/admin/ai-usage/models");
    expect(!!link).toBe(visible);
    if (link) {
      (link[1] as { onClick: () => void }).onClick();
      expect(useTerminalStore.getState().settingsModalOpen).toBe(false);
    }
  }
);
