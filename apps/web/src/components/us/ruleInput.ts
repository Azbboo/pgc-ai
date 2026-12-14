import type { ApiUsMonitorRuleCreateRequest } from "@pgc-ai/api-contract";
import { normalizeOccUnderlying, parseOccSymbol } from "@/lib/usOptionsHelpers";

type Kind = ApiUsMonitorRuleCreateRequest["rule_type"];
export const ruleNames: Record<Kind, string> = {
  STOCK_PRICE_ABOVE: "正股价达到上限",
  STOCK_PRICE_BELOW: "正股价达到下限",
  OPTION_PRICE_ABOVE: "权利金达到上限",
  OPTION_PRICE_BELOW: "权利金达到下限",
  OPTION_IV_ABOVE: "隐含波动率升至",
  OPTION_IV_BELOW: "隐含波动率降至",
  GEX_WALL_TOUCH: "触及关键墙位",
  ZERO_GAMMA_CROSS: "穿越零伽马位",
};

export function labelThreshold(kind: string, value: number) {
  const iv = kind.includes("_IV_");
  return iv ? Number((value * 100).toFixed(2)) + "%" : Number(value.toFixed(4)) + " 美元";
}

export function readTarget(kind: Kind, symbol: string, raw: string, underlying: string, today: string) {
  const iv = kind.includes("_IV_");
  const option = kind.startsWith("OPTION_");
  const code = option ? symbol.trim().toUpperCase() : underlying;
  const threshold = Number(raw) / (iv ? 100 : 1);
  const parsed = option ? parseOccSymbol(code) : null;
  const issue =
    option && (!parsed || parsed.underlying !== normalizeOccUnderlying(underlying))
      ? "请从当前标的选择合约，或填写完整合约代码。"
      : parsed && parsed.expiration < today
        ? "该合约已到期，请重新选择。"
        : !Number.isFinite(threshold) ||
            threshold < 0.0001 ||
            threshold > (iv ? 20 : 1_000_000) ||
            Math.abs(Math.round(threshold * 10000) - threshold * 10000) > 1e-6
          ? iv
            ? "波动率范围 0.01% 至 2000%，最多两位小数。"
            : "请填写大于零的金额，最多四位小数。"
          : "";
  return { threshold, code, issue, option, iv };
}
