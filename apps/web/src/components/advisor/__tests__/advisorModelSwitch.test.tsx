import React from "react";
import { expect, it, vi } from "vitest";
import { client, info, user, view } from "./advisorFixtures";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { SettingsModal } from "@/components/modals/SettingsModal";
import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { canReference } from "@/lib/researchSource";
import { AdvisorControlStrip } from "../AdvisorControlStrip";
import { AdvisorFallbackNotice } from "../AdvisorFallbackNotice";
import { Reply } from "@/components/workstation/CopilotReply";
import { WarRoomChatPane } from "@/components/agent/WarRoomChatPane";
import { advisorPatch, displayModelLabel, sanitizeModelNotice, type AdvisorThoughtState } from "../advisorTypes";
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
  expect(useTerminalStore.getState().preferredChatModelOwner).toBe("");
});

it("重开页面换账号，即使同名档案可用，首帧也不沿用上一账号的偏好", () => {
  const store = useTerminalStore.getState();
  store.setPreferredChatModel("pro");
  expect(useTerminalStore.getState().preferredChatModelOwner).toBe(user.user_id);
  const persisted = useTerminalStore.persist.getOptions().partialize!(useTerminalStore.getState());
  expect(persisted).toMatchObject({ preferredChatModel: "pro", preferredChatModelOwner: user.user_id });
  useAuthStore.getState().clearAuth();
  useTerminalStore.setState({ preferredChatModel: "pro", preferredChatModelOwner: user.user_id });
  useAuthStore.getState().setAuth({ ...user, user_id: "other" }, "other");
  function FirstFrame() {
    const { modelId } = useChatModels();
    return <span>{modelId}</span>;
  }
  expect(view(<FirstFrame />).html).toBe("<span>auto</span>");
  client.setQueryData(["chat-models", "other", useAuthStore.getState().generation], { models });
  expect(view(<FirstFrame />).html).toBe("<span>auto</span>");
  store.setPreferredChatModel("pro", "other");
  expect(view(<FirstFrame />).html).toBe("<span>pro</span>");
});

it.each([
  ["DeepSeek", "极速问答"], ["通义千问", "通用研判"], ["智谱", "深度推演"], ["Kimi", "长文复盘"],
  ["Anthropic 官方", "深度会诊"], ["Google Gemini", "多模态分析"], ["本地服务", "本地模型"],
])("旧预设 %s 在选择器和切换提示中使用相同别称", (label, alias) => {
  const { html } = view(<AdvisorControlStrip authenticated lens="balanced" onLens={vi.fn()}
    deepConsult={false} onDeep={vi.fn()} modelId="pro" modelOptions={[{ ...models[0], label }]} onModelChange={vi.fn()} />);
  expect(html).toContain(alias);
  expect(html).not.toContain(label);
  expect(displayModelLabel(label)).toBe(alias);
  expect(displayModelLabel(alias)).toBe(alias);
  expect(sanitizeModelNotice(`原选「${label}」`)).toBe(`原选「${alias}」`);
});

const legacy = {
  model_label: "Kimi", fallback_from_label: "DeepSeek", fallback_used: true,
  fallback_notice: "原选「DeepSeek」响应超时，已自动切换至备援模型「Kimi」。",
};
const mapped = "原选「极速问答」响应超时，已自动切换至备援模型「长文复盘」。";

function replyView(state: AdvisorThoughtState) {
  return view(<Reply msg={{ id: "id", role: "assistant", agent: "参谋", ts: "10:25", content: "观点",
    engineMode: "大模型", ...state }} source="大模型" inProgress={false} latest name="" />).html;
}

function chatView(state: AdvisorThoughtState) {
  return view(<WarRoomChatPane authenticated focusedName="" focusedSymbol="" lens="balanced"
    turns={[{ id: "id", role: "advisor", text: "观点", engineMode: "大模型交易参谋", ...state }]}
    streaming={false} deepConsult={false} suggestions={{}} chatInput="" onLens={vi.fn()}
    onChangeFocusedSymbol={vi.fn()} onClearFocusedSymbol={vi.fn()} onToggleDeepConsult={vi.fn()}
    onChangeChatInput={vi.fn()} onSendMessage={vi.fn()} onStopStreaming={vi.fn()} onClearTurns={vi.fn()}
    onRequireLogin={vi.fn()} onSelectPick={vi.fn()} onPickAction={vi.fn()} onResolveProposal={vi.fn()}
    onCopyText={vi.fn()} />).html;
}

it.each(["daily-review", "diagnose", "chat"])("%s 切换旧预设时，切换提示和页脚只显示业务别称", (source) => {
  const state = advisorPatch({}, source === "chat" ? "meta" : "done", legacy);
  expect(state).toMatchObject({ modelLabel: "长文复盘", fallbackFromLabel: "极速问答", fallbackNotice: mapped });
  const render = source === "chat" ? chatView : replyView;
  const saved = { modelLabel: legacy.model_label, fallbackUsed: true, fallbackNotice: legacy.fallback_notice };
  for (const html of [render(state), render(saved)]) {
    expect(html).toContain(mapped);
    expect(html).toMatch(/>长文复盘<\/span>/);
    expect(html).not.toMatch(/DeepSeek|Kimi/);
  }
});

it("包含预设词的自定义名称和正文原样保留", () => {
  const text = "原选「DeepSeek 专属」切换至「自选 Kimi」，来自 Kimi";
  const state = advisorPatch({}, "done", {
    model_label: "自选 Kimi", fallback_from_label: "DeepSeek 专属", fallback_notice: text, fallback_used: true,
  });
  expect(state).toMatchObject({ modelLabel: "自选 Kimi", fallbackFromLabel: "DeepSeek 专属", fallbackNotice: text });
  expect(replyView(state)).toContain(text);
  expect(chatView(state)).toContain(text);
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
