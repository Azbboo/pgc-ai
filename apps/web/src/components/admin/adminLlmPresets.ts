import type { ApiAdminLlmPreset, ApiProfileOutput } from "@pgc-ai/api-contract";

export const protocolNames = {
  openai: "OpenAI 兼容协议",
  anthropic: "Anthropic 协议",
  gemini: "Gemini 协议",
} as const;

export const protocols = (Object.keys(protocolNames) as ApiProfileOutput["protocol"][])
  .map((value) => ({ value, label: protocolNames[value] }));

export const presets: ApiAdminLlmPreset[] = [
  { label: "DeepSeek", protocol: "openai", base_url: "https://api.deepseek.com/v1", model: "deepseek-chat" },
  { label: "通义千问", protocol: "openai", base_url: "https://dashscope.aliyuncs.com/compatible-mode/v1", model: "qwen-plus" },
  { label: "智谱", protocol: "openai", base_url: "https://open.bigmodel.cn/api/paas/v4", model: "glm-4-plus" },
  { label: "Kimi", protocol: "openai", base_url: "https://api.moonshot.cn/v1", model: "moonshot-v1-8k" },
  { label: "Anthropic 官方", protocol: "anthropic", base_url: "https://api.anthropic.com/v1", model: "" },
  { label: "Google Gemini", protocol: "gemini", base_url: "https://generativelanguage.googleapis.com/v1beta", model: "" },
  { label: "本地服务", protocol: "openai", base_url: "http://localhost:11434/v1", model: "" },
  { label: "自定义", protocol: "openai", base_url: "", model: "" },
];
