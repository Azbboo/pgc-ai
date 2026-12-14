import type { Reading } from "./copilotReading";

const general = ["主线板块强不强？", "哪些证据推翻看多？", "主力资金流向如何？"];
const alternate = ["量能跟上了吗？", "哪些事件值得跟踪？", "支撑和压力在哪？"];

type Signal = Pick<Reading, "offset" | "change" | "position">;
const valid = (value: number | null) => value != null && Number.isFinite(value) ? value : 0;

export function copilotPrompts(reading?: Signal | null, rotate = false) {
  const change = valid(reading?.change ?? null);
  const offset = valid(reading?.offset ?? null);
  const position = valid(reading?.position ?? null);
  const strong = change >= 8.5 || (offset >= 10 && position >= 80 && position <= 100);
  const pullback = offset > 0 && change < 0;
  if (rotate) return strong || pullback || offset < 0 ? general : alternate;
  if (strong) return ["追高还是等分歧？", "筹码有没有松动？", "止盈防守看哪？"];
  if (pullback) return ["回踩均线能接吗？", "缩量洗盘还是出货？", "失效止损看哪？"];
  if (offset < 0) return ["跌破均线要走吗？", "哪里有强支撑？", "有没有反抽空间？"];
  return general;
}

export function tacticalQuestion(name: string) {
  return `请根据可核实的行情为${name}评估入场与防守点位。请分三行写出“入场区间 低价至高价”“防守位 止损价”“目标价 第一目标”，用具体数字和元表示，说明依据和失效条件。资料不足或不适合入场时请说明原因，不要猜价。`;
}
