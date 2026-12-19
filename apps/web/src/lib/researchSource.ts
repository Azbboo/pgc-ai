type Origin = {
  engineMode?: string;
  isStreaming?: boolean;
  stopped?: boolean;
  interrupted?: boolean;
};

/** A missing source or incomplete transmission must not be treated as a verified rules response. */
export function answerKind(engine?: string) {
  if (!engine) return "unknown";
  if (/降级|提示|中断|停止|暂不可用|错误/.test(engine)) return "notice";
  if (/零大模型|量化|规则核验/.test(engine)) return "rules";
  if (engine.startsWith("大模型")) return "model";
  return "unknown";
}

export function copilotSourceLabel(engine?: string) {
  if (engine==="服务降级") return engine;
  switch (answerKind(engine)) {
    case "model":
      return engine?.includes("双视角") ? "大模型双视角" : "大模型研判";
    case "rules":
      return "规则核验";
    case "notice":
      return "本次提示";
    default:
      return "来源待核对";
  }
}

export function canReference(answer: Origin) {
  if (answer.isStreaming || answer.interrupted || answer.stopped) return false;
  const kind = answerKind(answer.engineMode);
  return kind === "rules" || kind === "model";
}
