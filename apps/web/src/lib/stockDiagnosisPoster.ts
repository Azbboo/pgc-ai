import { getThemeColors } from "@/lib/themeColors";
import type { ColorScheme, OpticTheme } from "@/types/terminal";
import {
  COMPLIANCE_DISCLAIMER,
  EMPTY_AI_DIAGNOSIS_TEXT,
  formatShanghaiDate,
  formatShanghaiTimestamp,
  sanitizeAiConclusion,
  type StockDiagnosisExportContext,
} from "./stockDiagnosisMarkdown";

export interface PosterRenderOptions {
  opticTheme: OpticTheme;
  colorScheme?: ColorScheme;
  chartCanvas?: HTMLCanvasElement | null;
  scale?: number;
}

export interface PosterDownloadOptions extends PosterRenderOptions {
  revokeDelayMs?: number;
}

function isFiniteNum(v: unknown): v is number {
  return typeof v === "number" && Number.isFinite(v);
}

function drawRoundedRect(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  w: number,
  h: number,
  r: number
) {
  ctx.beginPath();
  if (typeof ctx.roundRect === "function") {
    ctx.roundRect(x, y, w, h, r);
  } else {
    ctx.rect(x, y, w, h);
  }
}

function wrapMultilineText(
  ctx: CanvasRenderingContext2D,
  raw: string,
  maxWidth: number,
  maxLines: number
): string[] {
  const paragraphs = (raw || "")
    .replace(/\r\n/g, "\n")
    .split("\n")
    .map((p) => p.trim())
    .filter(Boolean);
  if (paragraphs.length === 0) return [];

  const lines: string[] = [];
  let truncated = false;

  for (let pIdx = 0; pIdx < paragraphs.length; pIdx++) {
    const chars = Array.from(paragraphs[pIdx]);
    let cur = "";
    for (let i = 0; i < chars.length; i++) {
      const ch = chars[i];
      const candidate = cur + ch;
      if (ctx.measureText(candidate).width > maxWidth && cur) {
        lines.push(cur);
        cur = ch;
        if (lines.length >= maxLines) {
          truncated = true;
          break;
        }
      } else {
        cur = candidate;
      }
    }
    if (truncated) break;
    if (cur) {
      lines.push(cur);
      if (lines.length >= maxLines) {
        if (pIdx < paragraphs.length - 1) truncated = true;
        break;
      }
    }
  }

  if (truncated && lines.length > 0) {
    const last = lines[lines.length - 1];
    lines[lines.length - 1] = last.length > 1 ? `${last.slice(0, -1)}…` : "…";
  }
  return lines.slice(0, maxLines);
}

function fmtPrice(v: number | null | undefined): string {
  return isFiniteNum(v) && v > 0 ? `¥${v.toFixed(2)}` : "--";
}

function fmtSignedPct(v: number | null | undefined): string {
  if (!isFiniteNum(v)) return "--";
  const sign = v > 0 ? "+" : "";
  return `${sign}${v.toFixed(2)}%`;
}

export function buildDiagnosisPosterFilename(
  symbol: string,
  tradeDate?: string | null,
  now?: Date
): string {
  const safeSym = (symbol || "STOCK")
    .trim()
    .toUpperCase()
    .replace(/[^A-Z0-9._-]/g, "_");
  const datePart =
    tradeDate && /^\d{4}-\d{2}-\d{2}/.test(tradeDate.trim())
      ? tradeDate.trim().slice(0, 10)
      : formatShanghaiDate(now);
  return `PGC-AI_${safeSym}_${datePart}.png`;
}

/**
 * Renders a 2x Retina Optical-Darkroom Single-Stock Diagnosis Poster onto a Canvas 2D surface.
 * Gracefully degrades to a clean data-card layout if `chartCanvas` is absent or unreadable.
 */
export function renderStockDiagnosisPoster(
  ctxData: StockDiagnosisExportContext,
  options: PosterRenderOptions
): HTMLCanvasElement {
  const theme = getThemeColors(options.opticTheme, options.colorScheme ?? "red-up");
  const isLight = theme.isLight;
  const pal = {
    bg: theme.bgApp,
    panel: isLight ? "#FFFFFF" : "#0E1420",
    subtle: isLight ? "#EEF2F7" : "#151E2E",
    line: isLight ? "rgba(15,23,42,0.12)" : "rgba(148,163,184,0.18)",
    ink1: theme.ink1,
    ink2: theme.ink2,
    up: theme.up,
    down: theme.down,
    gold: theme.gold,
    optic: theme.optic,
    danger: "#EF4444",
    pass: "#10B981",
  };

  const W = 960;
  const padX = 36;
  const innerW = W - padX * 2;
  const hasChart =
    Boolean(options.chartCanvas) &&
    Number(options.chartCanvas?.width) > 0 &&
    Number(options.chartCanvas?.height) > 0;
  const chartBoxH = hasChart ? 328 : 148;
  const vpvrH = 74;
  const riskH = 196;
  const aiH = 186;
  const footerH = 54;
  const H = 148 + chartBoxH + 14 + vpvrH + 14 + riskH + 14 + aiH + footerH;
  const scale = isFiniteNum(options.scale) && options.scale > 0 ? options.scale : 2;

  const canvas = document.createElement("canvas");
  canvas.width = Math.round(W * scale);
  canvas.height = Math.round(H * scale);
  const ctx = canvas.getContext("2d");
  if (!ctx) throw new Error("画布上下文不可用，无法生成诊断海报");
  ctx.scale(scale, scale);

  const sans = "'Plus Jakarta Sans', 'PingFang SC', 'Microsoft YaHei', sans-serif";
  const mono = "'JetBrains Mono', ui-monospace, monospace";
  const sym = (ctxData.symbol || "").trim().toUpperCase() || "STOCK";
  const code = sym.split(".")[0] || sym;
  const name = (ctxData.name || "").trim() || code;
  const pct = isFiniteNum(ctxData.pctChg) ? ctxData.pctChg : null;
  const quoteColor = pct === null ? pal.ink1 : pct >= 0 ? pal.up : pal.down;

  // 1. Background & Ambient Glow
  ctx.fillStyle = pal.bg;
  ctx.fillRect(0, 0, W, H);

  const glow = ctx.createRadialGradient(180, 36, 12, 180, 36, 420);
  glow.addColorStop(0, pct !== null && pct < 0 ? theme.downRgba(0.14) : theme.upRgba(0.14));
  glow.addColorStop(1, "transparent");
  ctx.fillStyle = glow;
  ctx.fillRect(0, 0, W, 320);

  const barGrad = ctx.createLinearGradient(0, 0, W, 0);
  barGrad.addColorStop(0, pal.up);
  barGrad.addColorStop(0.5, pal.gold);
  barGrad.addColorStop(1, pal.optic);
  ctx.fillStyle = barGrad;
  ctx.fillRect(0, 0, W, 4);

  const drawCard = (x: number, y: number, w: number, h: number, fill = pal.panel) => {
    ctx.fillStyle = fill;
    ctx.strokeStyle = pal.line;
    ctx.lineWidth = 1;
    drawRoundedRect(ctx, x, y, w, h, 10);
    ctx.fill();
    ctx.stroke();
  };

  // 2. Title & Quote Header
  ctx.fillStyle = pal.optic;
  ctx.font = `700 12px ${mono}`;
  ctx.fillText("PGC-AI  单股诊断简报", padX, 34);

  const metaTag = [ctxData.periodLabel || "日K", ctxData.adjustLabel, ctxData.tradeDate]
    .filter(Boolean)
    .join(" · ");
  ctx.fillStyle = pal.ink2;
  ctx.font = `500 12px ${mono}`;
  ctx.textAlign = "right";
  ctx.fillText(metaTag || formatShanghaiDate(ctxData.generatedAt), W - padX, 34);
  ctx.textAlign = "left";

  ctx.fillStyle = pal.ink1;
  ctx.font = `800 30px ${sans}`;
  ctx.fillText(name, padX, 78);

  const nameWidth = ctx.measureText(name).width;
  ctx.fillStyle = pal.ink2;
  ctx.font = `600 16px ${mono}`;
  ctx.fillText(sym, padX + nameWidth + 14, 76);

  if (ctxData.industry) {
    const indX = padX + nameWidth + 14 + ctx.measureText(sym).width + 12;
    const indText = ctxData.industry.slice(0, 12);
    ctx.font = `600 12px ${sans}`;
    const indW = ctx.measureText(indText).width + 18;
    if (indX + indW < W - 260) {
      drawCard(indX, 56, indW, 24, pal.subtle);
      ctx.fillStyle = pal.ink2;
      ctx.fillText(indText, indX + 9, 72);
    }
  }

  // Price + Change pill on right
  ctx.textAlign = "right";
  ctx.fillStyle = quoteColor;
  ctx.font = `800 32px ${mono}`;
  ctx.fillText(fmtPrice(ctxData.price), W - padX, 76);

  const pctStr = fmtSignedPct(pct);
  ctx.font = `700 14px ${mono}`;
  const pctBadgeW = Math.max(82, ctx.measureText(pctStr).width + 20);
  drawCard(
    W - padX - pctBadgeW,
    88,
    pctBadgeW,
    26,
    pct !== null && pct < 0 ? theme.downRgba(0.14) : theme.upRgba(0.14)
  );
  ctx.fillStyle = quoteColor;
  ctx.fillText(pctStr, W - padX - 10, 106);

  ctx.textAlign = "left";
  ctx.fillStyle = pal.ink2;
  ctx.font = `500 12px ${mono}`;
  const turnText = isFiniteNum(ctxData.turnoverYi)
    ? `成交额 ${ctxData.turnoverYi.toFixed(2)}亿`
    : "成交额 --";
  ctx.fillText(turnText, padX, 106);

  // 3. K-Line Snapshot Area (or graceful Data Card Fallback)
  let curY = 132;
  drawCard(padX, curY, innerW, chartBoxH, pal.panel);
  let drewChart = false;
  if (hasChart && options.chartCanvas) {
    try {
      const src = options.chartCanvas;
      const pad = 10;
      const boxW = innerW - pad * 2;
      const boxH = chartBoxH - pad * 2;
      const ratio = Math.min(boxW / src.width, boxH / src.height);
      const dw = Math.max(1, src.width * ratio);
      const dh = Math.max(1, src.height * ratio);
      const dx = padX + pad + (boxW - dw) / 2;
      const dy = curY + pad + (boxH - dh) / 2;
      ctx.save();
      drawRoundedRect(ctx, padX + pad, curY + pad, boxW, boxH, 8);
      ctx.clip();
      ctx.drawImage(src, dx, dy, dw, dh);
      ctx.restore();
      drewChart = true;
    } catch {
      drewChart = false;
    }
  }
  if (!drewChart) {
    ctx.fillStyle = pal.optic;
    ctx.font = `700 13px ${sans}`;
    ctx.fillText("数据简报卡片模式", padX + 18, curY + 30);
    ctx.fillStyle = pal.ink2;
    ctx.font = `500 12px ${sans}`;
    ctx.fillText("主图画布暂不可用，已自动切换为纯数据诊断卡片（无走势截图）", padX + 18, curY + 52);

    const tiles = [
      { label: "最新价", value: fmtPrice(ctxData.price), color: quoteColor },
      { label: "涨跌幅", value: pctStr, color: quoteColor },
      {
        label: "成交额",
        value: isFiniteNum(ctxData.turnoverYi) ? `${ctxData.turnoverYi.toFixed(2)}亿` : "--",
        color: pal.ink1,
      },
      { label: "图表口径", value: metaTag || "日K", color: pal.ink1 },
    ];
    const tW = (innerW - 36 - 30) / 4;
    tiles.forEach((tile, idx) => {
      const tx = padX + 18 + idx * (tW + 10);
      drawCard(tx, curY + 70, tW, 60, pal.subtle);
      ctx.fillStyle = pal.ink2;
      ctx.font = `500 11px ${sans}`;
      ctx.fillText(tile.label, tx + 12, curY + 90);
      ctx.fillStyle = tile.color;
      ctx.font = `700 15px ${mono}`;
      ctx.fillText(tile.value, tx + 12, curY + 115, tW - 24);
    });
  }
  curY += chartBoxH + 14;

  // 4. Visible-Range Chip Distribution Summary Strip
  drawCard(padX, curY, innerW, vpvrH, pal.panel);
  ctx.fillStyle = pal.gold;
  ctx.fillRect(padX, curY + 14, 4, vpvrH - 28);
  ctx.fillStyle = pal.ink1;
  ctx.font = `700 13px ${sans}`;
  ctx.fillText("可见区间筹码分布", padX + 16, curY + 28);

  const vp = ctxData.vpvr;
  if (vp && isFiniteNum(vp.pocPrice) && isFiniteNum(vp.profitRatioPct) && isFiniteNum(vp.avgCost)) {
    const chips = [
      { label: "获利盘", val: `${vp.profitRatioPct.toFixed(1)}%`, col: vp.profitRatioPct >= 50 ? pal.up : pal.down },
      { label: "筹码主峰", val: `¥${vp.pocPrice.toFixed(2)}`, col: pal.gold },
      { label: "区间均成本", val: `¥${vp.avgCost.toFixed(2)}`, col: pal.ink1 },
      {
        label: "70% 密集区",
        val:
          isFiniteNum(vp.valPrice) && isFiniteNum(vp.vahPrice)
            ? `¥${vp.valPrice.toFixed(2)} ~ ¥${vp.vahPrice.toFixed(2)}`
            : "--",
        col: pal.optic,
      },
    ];
    let cx = padX + 16;
    chips.forEach((c) => {
      ctx.fillStyle = pal.ink2;
      ctx.font = `500 11px ${sans}`;
      ctx.fillText(c.label, cx, curY + 54);
      const lw = ctx.measureText(c.label).width;
      ctx.fillStyle = c.col;
      ctx.font = `700 14px ${mono}`;
      ctx.fillText(c.val, cx + lw + 6, curY + 55);
      cx += lw + ctx.measureText(c.val).width + 32;
    });
  } else {
    ctx.fillStyle = pal.ink2;
    ctx.font = `500 12px ${sans}`;
    ctx.fillText("当前未开启筹码分布或暂无有效区间筹码数据", padX + 16, curY + 54);
  }
  curY += vpvrH + 14;

  // 5. O2 8-Item Pre-Trade Risk Matrix (4x2 grid)
  drawCard(padX, curY, innerW, riskH, pal.panel);
  ctx.fillStyle = pal.ink1;
  ctx.font = `700 14px ${sans}`;
  ctx.fillText("交易前 8 项风控体检矩阵", padX + 16, curY + 28);

  const cl = ctxData.checklist;
  ctx.textAlign = "right";
  ctx.font = `600 12px ${mono}`;
  ctx.fillStyle = pal.ink2;
  ctx.fillText(
    cl && cl.overallLevel !== "unknown" ? cl.summaryText : "待补充风控数据",
    W - padX - 16,
    curY + 28
  );
  ctx.textAlign = "left";

  const items = cl?.items?.slice(0, 8) ?? [];
  const cols = 4;
  const cellGap = 10;
  const cellW = (innerW - 32 - cellGap * (cols - 1)) / cols;
  const cellH = 66;
  const dotColors: Record<string, string> = {
    danger: pal.danger,
    warn: pal.gold,
    pass: pal.pass,
    unknown: pal.ink2,
  };
  if (items.length === 0) {
    ctx.fillStyle = pal.ink2;
    ctx.font = `500 12px ${sans}`;
    ctx.fillText("暂无可核对的 8 项风控明细", padX + 16, curY + 72);
  } else {
    items.forEach((item, idx) => {
      const col = idx % cols;
      const row = Math.floor(idx / cols);
      const x = padX + 16 + col * (cellW + cellGap);
      const y = curY + 44 + row * (cellH + 10);
      drawCard(x, y, cellW, cellH, pal.subtle);

      const dotCol = dotColors[item.status] ?? pal.ink2;
      ctx.fillStyle = dotCol;
      ctx.beginPath();
      ctx.arc(x + 14, y + 20, 4.5, 0, Math.PI * 2);
      ctx.fill();

      ctx.fillStyle = pal.ink2;
      ctx.font = `500 11px ${sans}`;
      ctx.fillText(item.label, x + 26, y + 24, cellW - 36);

      ctx.fillStyle = item.status === "unknown" ? pal.ink2 : dotCol;
      ctx.font = `700 13px ${mono}`;
      ctx.fillText(item.value_text || "暂无", x + 12, y + 50, cellW - 24);
    });
  }
  curY += riskH + 14;

  // 6. AI Copilot Core Conclusion Card
  drawCard(padX, curY, innerW, aiH, pal.panel);
  ctx.fillStyle = pal.optic;
  ctx.fillRect(padX, curY + 14, 4, aiH - 28);
  ctx.fillStyle = pal.ink1;
  ctx.font = `700 14px ${sans}`;
  ctx.fillText("AI 副驾驶核心结论", padX + 16, curY + 28);

  const cleanedAi = sanitizeAiConclusion(ctxData.aiConclusion);
  ctx.fillStyle = cleanedAi ? pal.ink1 : pal.ink2;
  ctx.font = `500 13px ${sans}`;
  const wrapped = wrapMultilineText(
    ctx,
    cleanedAi || `${EMPTY_AI_DIAGNOSIS_TEXT}，可在右侧 AI 副驾驶发起个股诊股后重新导出。`,
    innerW - 36,
    6
  );
  wrapped.forEach((line, idx) => {
    ctx.fillText(line, padX + 16, curY + 54 + idx * 21);
  });

  // 7. Brand Watermark & Compliance Footer
  ctx.fillStyle = pal.ink2;
  ctx.font = `500 11px ${sans}`;
  ctx.fillText(`PGC-AI 实盘工作台 · ${COMPLIANCE_DISCLAIMER}`, padX, H - 20);
  ctx.textAlign = "right";
  ctx.font = `600 11px ${mono}`;
  ctx.fillText(formatShanghaiTimestamp(ctxData.generatedAt), W - padX, H - 20);
  ctx.textAlign = "left";

  return canvas;
}

export function exportCanvasToPngBlob(canvas: HTMLCanvasElement): Promise<Blob> {
  return new Promise((resolve, reject) => {
    if (typeof canvas.toBlob !== "function") {
      reject(new Error("当前环境不支持画布导出"));
      return;
    }
    canvas.toBlob((blob) => {
      if (!blob || blob.size === 0) {
        reject(new Error("未能生成有效的 PNG 图像"));
        return;
      }
      resolve(blob);
    }, "image/png");
  });
}

export async function downloadStockDiagnosisPoster(
  ctxData: StockDiagnosisExportContext,
  options: PosterDownloadOptions
): Promise<{ blob: Blob; filename: string }> {
  const canvas = renderStockDiagnosisPoster(ctxData, options);
  const blob = await exportCanvasToPngBlob(canvas);
  const filename = buildDiagnosisPosterFilename(ctxData.symbol, ctxData.tradeDate);
  const url = URL.createObjectURL(blob);
  try {
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    link.style.display = "none";
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
  } finally {
    const delay = options.revokeDelayMs ?? 1000;
    if (delay <= 0) {
      URL.revokeObjectURL(url);
    } else {
      globalThis.setTimeout(() => URL.revokeObjectURL(url), delay);
    }
  }
  return { blob, filename };
}
