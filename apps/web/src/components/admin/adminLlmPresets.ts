import type { ApiAdminLlmPreset, ApiProfileOutput } from "@pgc-ai/api-contract";

export const protocolNames = {
  openai: "OpenAI 兼容协议",
  anthropic: "Anthropic 协议",
  gemini: "Gemini 协议",
} as const;

export const protocols = (Object.keys(protocolNames) as ApiProfileOutput["protocol"][])
  .map((value) => ({ value, label: protocolNames[value] }));

type Preset = Omit<ApiAdminLlmPreset, "label"> & { presetLabel: string; defaultDisplayName: string };

export const presets: Preset[] = [
  { presetLabel: "深度推理预设", defaultDisplayName: "极速问答", protocol: "openai", base_url: "https://api.deepseek.com/v1", model: "deepseek-chat" },
  { presetLabel: "通义预设", defaultDisplayName: "通用研判", protocol: "openai", base_url: "https://dashscope.aliyuncs.com/compatible-mode/v1", model: "qwen-plus" },
  { presetLabel: "智谱预设", defaultDisplayName: "深度推演", protocol: "openai", base_url: "https://open.bigmodel.cn/api/paas/v4", model: "glm-4-plus" },
  { presetLabel: "长文预设", defaultDisplayName: "长文复盘", protocol: "openai", base_url: "https://api.moonshot.cn/v1", model: "moonshot-v1-8k" },
  { presetLabel: "Anthropic 预设", defaultDisplayName: "深度会诊", protocol: "anthropic", base_url: "https://api.anthropic.com/v1", model: "" },
  { presetLabel: "Gemini 预设", defaultDisplayName: "多模态分析", protocol: "gemini", base_url: "https://generativelanguage.googleapis.com/v1beta", model: "" },
  { presetLabel: "本地服务", defaultDisplayName: "本地模型", protocol: "openai", base_url: "http://localhost:11434/v1", model: "" },
  { presetLabel: "自定义", defaultDisplayName: "", protocol: "openai", base_url: "", model: "" },
];

export function isBuiltinAddress(url: string) {
  return presets.some((p) => p.base_url.startsWith("https://") && p.base_url === url.trim().replace(/\/+$/, ""));
}
