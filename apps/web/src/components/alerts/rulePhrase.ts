import { validThreshold, type RuleType } from "./priceRule";

type Trigger = { type: RuleType; price: string };
const patterns: [RegExp, RuleType][] = [
  [
    /^(?:股价|价格)?(?:下穿|下跌至|跌破|跌到|跌至|回落到|回落至|低于|不高于|小于等于|<=|≤)([0-9.]+)元?$/,
    "PRICE_BELOW",
  ],
  [/^(?:止损[价线]?|防守[价线])(?:设为|设在|为|在|跌破|<=|≤)?([0-9.]+)元?$/, "STOP_LOSS"],
  [/^(?:股价|价格)?(?:上穿|上涨至|涨到|涨至|突破|高于|不低于|大于等于|>=|≥)([0-9.]+)元?$/, "PRICE_ABOVE"],
  [/^涨幅(?:超过|达到|不低于|大于等于|大于|>=|≥)?([0-9.]+)%$/, "PCT_SURGE"],
  [/^量比(?:超过|达到|不低于|大于等于|大于|>=|≥)?([0-9.]+)倍?$/, "VOL_SPIKE"],
];

export function parseRulePhrase(input: string, symbol: string, name: string): Trigger | null {
  const trimmed = input.normalize("NFKC").trim().toUpperCase();
  // Refuse an ambiguous amount, a second instruction or an approximate threshold.
  if (/[\d.]\s+[\d.]/.test(trimmed) || trimmed.length > 100) return null;
  let value = trimmed
    .replace(/\s/g, "")
    .replace(/[。!]+$/, "")
    .replace(/^(?:请)?(?:帮我)?(?:盯住|盯着|留意|盯一下)?(?:当|如果|在)?/, "")
    .replace(/(?:时|的时候)?(?:,)?(?:请)?(?:通知我|提醒我|提醒|通知)(?:一下)?$/, "");
  for (const prefix of [symbol.toUpperCase(), name.normalize("NFKC").toUpperCase(), symbol.split(".")[0]]) {
    if (!prefix || !value.startsWith(prefix)) continue;
    value = value.slice(prefix.length).replace(/^[,的]/, "");
    break;
  }
  for (const [pattern, type] of patterns) {
    const match = value.match(pattern);
    if (match && validThreshold(match[1])) return { type, price: match[1] };
  }
  return null;
}
