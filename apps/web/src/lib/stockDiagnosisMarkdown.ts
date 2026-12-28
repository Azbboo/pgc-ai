import type { PreTradeRiskChecklist } from "@/components/workstation/riskChecklistModel";

export interface StockDiagnosisVpvrSummary {
  pocPrice: number;
  profitRatioPct: number;
  avgCost: number;
  valPrice?: number;
  vahPrice?: number;
  weightMode?: "turnover" | "equal";
  barCount?: number;
}

export interface StockDiagnosisExportContext {
  symbol: string;
  name: string;
  industry?: string | null;
  price?: number | null;
  pctChg?: number | null;
  turnoverYi?: number | null;
  tradeDate?: string | null;
  periodLabel?: string;
  adjustLabel?: string;
  vpvr?: StockDiagnosisVpvrSummary | null;
  checklist?: PreTradeRiskChecklist | null;
  aiConclusion?: string | null;
  generatedAt?: Date | string;
}

export const COMPLIANCE_DISCLAIMER = "本内容仅供参考，不构成投资建议";
export const EMPTY_AI_DIAGNOSIS_TEXT = "尚未生成 AI 诊断";

function isFiniteNum(v: unknown): v is number {
  return typeof v === "number" && Number.isFinite(v);
}

export function formatShanghaiTimestamp(input?: Date | string): string {
  const date =
    input instanceof Date
      ? input
      : typeof input === "string" && input.trim()
        ? new Date(input)
        : new Date();
  const valid = Number.isFinite(date.getTime()) ? date : new Date();
  try {
    const parts = new Intl.DateTimeFormat("zh-CN", {
      timeZone: "Asia/Shanghai",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
      hour12: false,
    }).formatToParts(valid);
    const map = Object.fromEntries(parts.map((p) => [p.type, p.value]));
    const hour = map.hour === "24" ? "00" : map.hour;
    return `${map.year}-${map.month}-${map.day} ${hour}:${map.minute}:${map.second} (上海时间)`;
  } catch {
    return `${valid.toISOString().slice(0, 19).replace("T", " ")} (上海时间)`;
  }
}

export function formatShanghaiDate(input?: Date | string): string {
  return formatShanghaiTimestamp(input).slice(0, 10);
}

/**
 * Strips redundant control tags, hidden thinking blocks, and noisy markup from AI replies.
 */
export function sanitizeAiConclusion(raw?: string | null): string {
  if (!raw || typeof raw !== "string") return "";
  const cleaned = raw
    .replace(/<think>[\s\S]*?<\/think>/gi, "")
    .replace(/<!--[\s\S]*?-->/g, "")
    .replace(/\[\[[^\]]+\]\]/g, "")
    .replace(/\[(?:ACTION_CARD|TACTICAL_BAND|CHAN_META|TOOL_CALL|SYSTEM)[^\]]*\]/gi, "")
    .replace(/<\/?[a-z][a-z0-9_-]*(?:\s[^>]*)?>/gi, "")
    .replace(/```[\s\S]*?```/g, (block) => block.replace(/```[a-z0-9_-]*\n?/gi, "").trim())
    .replace(/\r\n/g, "\n")
    .replace(/[ \t]+\n/g, "\n")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
  return cleaned;
}

function fmtPrice(v: number | null | undefined): string {
  return isFiniteNum(v) && v > 0 ? `¥${v.toFixed(2)}` : "—";
}

function fmtSignedPct(v: number | null | undefined): string {
  if (!isFiniteNum(v)) return "—";
  const sign = v > 0 ? "+" : "";
  return `${sign}${v.toFixed(2)}%`;
}

function fmtTurnover(v: number | null | undefined): string {
  return isFiniteNum(v) && v >= 0 ? `${v.toFixed(2)}亿` : "—";
}

export function buildStockDiagnosisMarkdown(ctx: StockDiagnosisExportContext): string {
  const sym = (ctx.symbol || "").trim().toUpperCase() || "UNKNOWN";
  const code = sym.split(".")[0] || sym;
  const name = (ctx.name || "").trim() || code;
  const ts = formatShanghaiTimestamp(ctx.generatedAt);

  const lines: string[] = [];
  lines.push(`# ${name}（${sym}）单股诊断简报`);
  lines.push("");

  // 1. Basic Quote & Context
  lines.push("## 一、标的概览");
  const meta: string[] = [];
  meta.push(`- **标的**：${name}（\`${sym}\`）${ctx.industry ? ` · ${ctx.industry}` : ""}`);
  meta.push(`- **现价 / 涨跌幅**：${fmtPrice(ctx.price)}（${fmtSignedPct(ctx.pctChg)}）`);
  if (isFiniteNum(ctx.turnoverYi) && ctx.turnoverYi >= 0) {
    meta.push(`- **成交额**：${fmtTurnover(ctx.turnoverYi)}`);
  }
  const chartDesc = [ctx.periodLabel, ctx.adjustLabel].filter(Boolean).join(" · ");
  if (chartDesc) {
    meta.push(`- **图表口径**：${chartDesc}`);
  }
  if (ctx.tradeDate) {
    meta.push(`- **行情日期**：${ctx.tradeDate}`);
  }
  lines.push(...meta);
  lines.push("");

  // 2. Visible-Range Chip Distribution (only when available)
  const v = ctx.vpvr;
  if (
    v &&
    isFiniteNum(v.pocPrice) &&
    isFiniteNum(v.profitRatioPct) &&
    isFiniteNum(v.avgCost)
  ) {
    lines.push("## 二、可见区间筹码分布");
    lines.push(`- **获利盘比例**：${v.profitRatioPct.toFixed(1)}%`);
    lines.push(`- **筹码主峰价**：¥${v.pocPrice.toFixed(2)}`);
    lines.push(`- **区间均成本**：¥${v.avgCost.toFixed(2)}`);
    if (isFiniteNum(v.valPrice) && isFiniteNum(v.vahPrice)) {
      lines.push(`- **70% 密集区间**：¥${v.valPrice.toFixed(2)} ~ ¥${v.vahPrice.toFixed(2)}`);
    }
    if (v.weightMode === "equal") {
      lines.push("- **权重说明**：可见区间含缺失成交额交易日，已降级为等权估算");
    }
    lines.push("");
  }

  // 3. O2 Pre-Trade 8-Item Risk Checklist Summary
  lines.push("## 交易前 8 项风控体检摘要");
  const cl = ctx.checklist;
  if (!cl || cl.overallLevel === "unknown") {
    lines.push("- 暂无完整风控体检数据，请登录后在右侧「情报」核验。");
  } else {
    lines.push(
      `- **体检总览**：${cl.counts.danger} 项高危 · ${cl.counts.warn} 项留意 · ${cl.counts.pass} 项通过${
        cl.counts.unknown > 0 ? ` · ${cl.counts.unknown} 项待补` : ""
      }`
    );
    const flagged = cl.items.filter(
      (item) => item.status === "danger" || item.status === "warn"
    );
    if (flagged.length === 0) {
      lines.push("- 未检出高危红灯或留意黄灯项。");
    } else {
      for (const item of flagged) {
        const badge = item.status === "danger" ? "[高危]" : "[留意]";
        lines.push(`- ${badge} **${item.label}**：${item.value_text}（${item.detail_text}）`);
      }
    }
  }
  lines.push("");

  // 4. AI Copilot Core Conclusion
  lines.push("## AI 副驾驶核心结论");
  const conclusion = sanitizeAiConclusion(ctx.aiConclusion);
  if (conclusion) {
    const trimmed = conclusion.length > 900 ? `${conclusion.slice(0, 899)}…` : conclusion;
    lines.push(trimmed);
  } else {
    lines.push(EMPTY_AI_DIAGNOSIS_TEXT);
  }
  lines.push("");

  // 5. Timestamp & Compliance Disclaimer
  lines.push("---");
  lines.push(`> 生成时间：${ts}`);
  lines.push(`> 合规提示：${COMPLIANCE_DISCLAIMER}。`);

  return lines.join("\n");
}
