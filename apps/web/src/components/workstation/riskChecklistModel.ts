import type {
  CapitalFlowDayPoint,
  FundamentalsAnnouncement,
  RiskCheckItem,
  RiskItemStatus,
  StockFundamentalsResponse,
} from "@/lib/fundamentalsApi";
import type { IntelStockDossier } from "@/types/intel";

export type PreTradeRiskItem = RiskCheckItem;

export interface TaggedAnnouncement extends FundamentalsAnnouncement {
  severity: "danger" | "warn" | "info";
}

export interface LiquidityInput {
  turnoverYi?: number | null;
  price?: number | null;
  pctChg?: number | null;
}

export interface PreTradeRiskChecklist {
  items: PreTradeRiskItem[];
  counts: { danger: number; warn: number; pass: number; unknown: number };
  overallLevel: RiskItemStatus;
  overallLabel: string;
  summaryText: string;
  announcements: TaggedAnnouncement[];
  flowDays: CapitalFlowDayPoint[];
  sanitizedFlowDays: number;
}

const DANGER_ANN_RE = /减持|解禁|立案|处罚|退市|违规|冻结|违约|诉讼/;
const WARN_ANN_RE = /问询|关注函|警示函|风险提示|异常波动|监管函/;

function nonNegFinite(v: unknown): number | null {
  return typeof v === "number" && Number.isFinite(v) && v >= 0 ? v : null;
}

function numFinite(v: unknown): number | null {
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

function unknownItem(key: string, label: string, detail: string): PreTradeRiskItem {
  return { key, label, status: "unknown", value_text: "暂无", detail_text: detail };
}

function buildAnomalyItem(anomaly?: IntelStockDossier["anomaly"] | null): PreTradeRiskItem {
  if (!anomaly) {
    return unknownItem("regulatory_anomaly", "10 / 30 日监管异动", "暂无 10/30 日监管异动偏离数据");
  }
  const room = numFinite(anomaly.room_to_trigger_pct);
  const d10 = numFinite(anomaly.dev_10d_pct);
  const d30 = numFinite(anomaly.dev_30d_pct);
  const triggered = anomaly.t1_status === "TRIGGERED" || anomaly.t1_status === "NO_ROOM";
  const status: RiskItemStatus =
    anomaly.risk_level === "DANGER" || triggered || (room !== null && room <= 15)
      ? "danger"
      : anomaly.risk_level === "WATCH" || (room !== null && room <= 35)
        ? "warn"
        : room !== null || d10 !== null || d30 !== null
          ? "pass"
          : "unknown";
  const value_text =
    status === "unknown"
      ? "暂无"
      : triggered
        ? "触及异动"
        : room !== null
          ? `余 ${room.toFixed(1)}%`
          : status === "danger"
            ? "红线预警"
            : status === "warn"
              ? "临近异动"
              : "空间充裕";
  const detail_text =
    anomaly.forecast_note ||
    (d10 !== null && d30 !== null
      ? `10日偏离 ${d10.toFixed(1)}% / 30日偏离 ${d30.toFixed(1)}%`
      : "依据近 10/30 日偏离度评估监管空间");
  return { key: "regulatory_anomaly", label: "10 / 30 日监管异动", status, value_text, detail_text };
}

function buildLiquidityItem(
  fundamentals?: StockFundamentalsResponse | null,
  quote?: LiquidityInput | null
): PreTradeRiskItem {
  const amt = nonNegFinite(quote?.turnoverYi) ?? nonNegFinite(fundamentals?.latest_turnover_yi);
  if (amt === null) {
    return unknownItem("intraday_liquidity", "日内流动性", "暂无当日或近期成交额数据");
  }
  const status: RiskItemStatus = amt >= 3 ? "pass" : amt >= 1 ? "warn" : "danger";
  const detail_text =
    status === "pass"
      ? "成交额 ≥ 3亿，进出流动性充裕"
      : status === "warn"
        ? "成交额 1–3亿，注意承接与滑点控制"
        : "成交额 < 1亿，流动性偏弱谨防冲击成本";
  return { key: "intraday_liquidity", label: "日内流动性", status, value_text: `${amt.toFixed(2)}亿`, detail_text };
}

export function buildPreTradeRiskChecklist(
  fundamentals?: StockFundamentalsResponse | null,
  quoteOrLiquidity?: LiquidityInput | null,
  anomalyData?: IntelStockDossier["anomaly"] | null
): PreTradeRiskChecklist {
  const backendMap = new Map<string, RiskCheckItem>();
  for (const item of fundamentals?.risk_items ?? []) {
    backendMap.set(item.key, item);
  }
  const pick = (key: string, label: string, detail: string) =>
    backendMap.get(key) ?? unknownItem(key, label, detail);

  const items: PreTradeRiskItem[] = [
    pick("st_suspend", "ST / 停牌", "暂无风险警示与停牌核验数据"),
    pick("earnings_forecast", "业绩预告", "近期暂无业绩预告披露"),
    pick("announcements_30d", "近 30 日排雷公告", "暂无近 30 日排雷公告核验数据"),
    buildAnomalyItem(anomalyData),
    buildLiquidityItem(fundamentals, quoteOrLiquidity),
    pick("chip_holders", "股东户数筹码", "暂无最新股东户数与筹码变动数据"),
    pick("capital_flow_5d", "近 5 日主力/融资/北向", "近 5 日无有效主力/融资/北向资金流数据"),
    pick("disclosure_window", "财报披露窗口", "暂无有效未来财报预约披露日"),
  ];

  const counts = { danger: 0, warn: 0, pass: 0, unknown: 0 };
  for (const it of items) counts[it.status] += 1;

  const allUnknown = counts.unknown === items.length;
  const overallLevel: RiskItemStatus = allUnknown
    ? "unknown"
    : counts.danger > 0
      ? "danger"
      : counts.warn > 0
        ? "warn"
        : "pass";
  const overallLabel =
    allUnknown ? "待补充数据" : overallLevel === "danger" ? "存在高危项" : overallLevel === "warn" ? "需留意风险" : "体检通过";
  const summaryText = allUnknown
    ? "待补充数据"
    : `${counts.danger} 项高危 · ${counts.warn} 项留意 · ${counts.pass} 项通过`;

  const announcements: TaggedAnnouncement[] = (fundamentals?.recent_announcements ?? []).map((a) => ({
    ...a,
    severity: DANGER_ANN_RE.test(a.title) ? "danger" : WARN_ANN_RE.test(a.title) ? "warn" : "info",
  }));

  return {
    items,
    counts,
    overallLevel,
    overallLabel,
    summaryText,
    announcements,
    flowDays: fundamentals?.capital_flow_5d?.days ?? [],
    sanitizedFlowDays: fundamentals?.capital_flow_5d?.sanitized_days ?? 0,
  };
}

export function buildDeepRiskPrompt(
  stockName: string,
  symbol: string,
  checklist: PreTradeRiskChecklist
): string {
  const code = symbol.split(".")[0];
  const dangers = checklist.items.filter((i) => i.status === "danger").map((i) => `${i.label}：${i.value_text}`);
  const warns = checklist.items.filter((i) => i.status === "warn").map((i) => `${i.label}：${i.value_text}`);
  const parts: string[] = [];
  if (dangers.length > 0) parts.push(`高危项【${dangers.join("；")}】`);
  if (warns.length > 0) parts.push(`留意项【${warns.join("；")}】`);
  const summary = parts.length > 0 ? parts.join("，") : `当前 ${checklist.summaryText}，未检出显著高危红灯`;
  const prompt = `请针对${stockName}(${code})交易前8项风控体检做深度排雷研判：${summary}。请逐项评估是否存在一票否决雷点，并给出次日仓位与风控应对建议。`;
  return prompt.length > 360 ? `${prompt.slice(0, 357)}...` : prompt;
}
