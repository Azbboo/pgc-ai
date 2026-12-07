import { getThemeColors } from "@/lib/themeColors";
import type { ColorScheme, OpticTheme } from "@/types/core";
import type { SafetySpaceDayCell, SafetySpaceMatrixResponse } from "@/types/theme";

function fmtSignedPct(v: number): string {
  const safe = Number.isFinite(v) ? v : 0;
  return `${safe >= 0 ? "+" : ""}${safe.toFixed(2)}%`;
}

function tileColors(
  cell: SafetySpaceDayCell,
  isLight: boolean
): { bg: string; text: string; border: string } {
  if (cell.status === "LIMIT_UP") {
    return isLight
      ? { bg: "#FBBF24", text: "#451A03", border: "#F59E0B" }
      : { bg: "rgba(245, 158, 11, 0.85)", text: "#1E1202", border: "rgba(251, 191, 36, 0.9)" };
  }
  if (cell.status === "PARTIAL") {
    return isLight
      ? { bg: "#FEF3C7", text: "#78350F", border: "#FDE68A" }
      : { bg: "rgba(245, 158, 11, 0.22)", text: "#FDE68A", border: "rgba(245, 158, 11, 0.35)" };
  }
  if (cell.status === "TRIGGERED") {
    return isLight
      ? { bg: "#FCE7F3", text: "#9D174D", border: "#F9A8D4" }
      : { bg: "rgba(192, 132, 252, 0.25)", text: "#F3E8FF", border: "rgba(192, 132, 252, 0.5)" };
  }
  return isLight
    ? { bg: "#E0ECF8", text: "#334155", border: "#CBD5E1" }
    : { bg: "rgba(56, 189, 248, 0.14)", text: "#94A3B8", border: "rgba(56, 189, 248, 0.22)" };
}

/**
 * Generates and downloads a 2x Retina PNG of the 10-day safety space matrix.
 * Pure browser Canvas — zero external dependencies, 100% pure A-share trader terminology.
 */
export function exportSafetySpacePoster(
  payload: SafetySpaceMatrixResponse,
  opticTheme: OpticTheme = "midnight",
  colorScheme: ColorScheme = "red-up"
): void {
  const rows = payload.rows.slice(0, 20);
  if (rows.length === 0) return;

  const theme = getThemeColors(opticTheme, colorScheme);
  const isLight = theme.isLight;

  const W = 1280;
  const headerH = 74;
  const colHeadH = 48;
  const rowH = 56;
  const footerH = 38;
  const padX = 24;
  const H = headerH + colHeadH + rows.length * rowH + footerH + 16;
  const scale = 2;

  const canvas = document.createElement("canvas");
  canvas.width = W * scale;
  canvas.height = H * scale;
  const ctx = canvas.getContext("2d");
  if (!ctx) return;
  ctx.scale(scale, scale);

  const sans = "'Plus Jakarta Sans', 'PingFang SC', 'Microsoft YaHei', sans-serif";
  const mono = "'JetBrains Mono', ui-monospace, monospace";

  // Background
  ctx.fillStyle = isLight ? "#FFFFFF" : theme.bgApp;
  ctx.fillRect(0, 0, W, H);

  // Title & subtitle
  ctx.fillStyle = theme.ink1;
  ctx.font = `700 24px ${sans}`;
  ctx.fillText(`未来十日安全空间（${payload.pool_label}）`, padX, 38);

  const modeTxt = payload.mode === "EXACT" ? "精确扣指数偏离" : "简化纯涨幅估算";
  const idxTxt =
    payload.mode === "EXACT" && payload.assumed_index_pct !== 0
      ? ` · 大盘假设 ${payload.assumed_index_pct >= 0 ? "+" : ""}${payload.assumed_index_pct.toFixed(1)}%/日`
      : "";
  ctx.fillStyle = theme.ink2;
  ctx.font = `500 12px ${sans}`;
  ctx.fillText(`基准交易日 ${payload.trade_date} · ${modeTxt}${idxTxt}`, padX, 58);

  // Legend pills
  const legends: Array<{ label: string; bg: string; border: string }> = [
    {
      label: "可涨停",
      bg: isLight ? "#FBBF24" : "rgba(245, 158, 11, 0.85)",
      border: "#F59E0B",
    },
    {
      label: "可涨",
      bg: isLight ? "#FEF3C7" : "rgba(245, 158, 11, 0.22)",
      border: "rgba(245, 158, 11, 0.45)",
    },
    {
      label: "无空间",
      bg: isLight ? "#E0ECF8" : "rgba(56, 189, 248, 0.14)",
      border: "rgba(56, 189, 248, 0.3)",
    },
  ];
  let lx = W - padX - 270;
  for (const lg of legends) {
    ctx.fillStyle = lg.bg;
    ctx.strokeStyle = lg.border;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.roundRect(lx, 24, 22, 14, 3);
    ctx.fill();
    ctx.stroke();

    ctx.fillStyle = theme.ink2;
    ctx.font = `500 12px ${sans}`;
    ctx.fillText(lg.label, lx + 28, 35);
    lx += 90;
  }

  // Column geometry
  const stockColW = 152;
  const cumColW = 112;
  const dayAreaW = W - padX * 2 - stockColW - cumColW;
  const dayColW = dayAreaW / 10;

  // Table header strip
  const headY = headerH;
  ctx.fillStyle = isLight ? "#FCE7EA" : theme.upRgba(0.14);
  ctx.beginPath();
  ctx.roundRect(padX, headY, W - padX * 2, colHeadH, 6);
  ctx.fill();

  ctx.fillStyle = theme.ink1;
  ctx.font = `600 13px ${sans}`;
  ctx.fillText("股票", padX + 12, headY + 29);

  payload.future_dates.slice(0, 10).forEach((fd, idx) => {
    const cx = padX + stockColW + idx * dayColW + dayColW / 2;
    ctx.textAlign = "center";
    ctx.fillStyle = theme.ink1;
    ctx.font = `600 12px ${mono}`;
    ctx.fillText(fd.label, cx, headY + 20);
    ctx.fillStyle = theme.ink2;
    ctx.font = `500 11px ${mono}`;
    ctx.fillText(fd.mmdd, cx, headY + 36);
  });

  ctx.textAlign = "right";
  ctx.fillStyle = theme.ink1;
  ctx.font = `600 13px ${sans}`;
  ctx.fillText("T+10累计可涨", W - padX - 12, headY + 29);
  ctx.textAlign = "left";

  // Rows
  rows.forEach((row, rIdx) => {
    const ry = headY + colHeadH + rIdx * rowH;

    // Row divider
    ctx.strokeStyle = isLight ? "rgba(15, 23, 42, 0.07)" : "rgba(148, 163, 184, 0.12)";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(padX, ry + rowH);
    ctx.lineTo(W - padX, ry + rowH);
    ctx.stroke();

    // Stock name + code
    ctx.fillStyle = theme.ink1;
    ctx.font = `600 14px ${sans}`;
    ctx.fillText(row.name.slice(0, 6), padX + 10, ry + 24);

    ctx.fillStyle = theme.ink2;
    ctx.font = `500 11px ${mono}`;
    const boardTag = row.boards > 0 ? ` · ${row.boards}板` : "";
    ctx.fillText(`${row.code}${boardTag}`, padX + 10, ry + 42);

    // T+1..T+10 cells
    row.days.slice(0, 10).forEach((cell, cIdx) => {
      const tx = padX + stockColW + cIdx * dayColW + 4;
      const ty = ry + 7;
      const tw = dayColW - 8;
      const th = rowH - 14;
      const pal = tileColors(cell, isLight);

      ctx.fillStyle = pal.bg;
      ctx.strokeStyle = pal.border;
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.roundRect(tx, ty, tw, th, 4);
      ctx.fill();
      ctx.stroke();

      ctx.fillStyle = pal.text;
      ctx.textAlign = "center";
      ctx.font = `${cell.status === "LIMIT_UP" ? 700 : 500} 12px ${mono}`;
      ctx.fillText(fmtSignedPct(cell.pct_chg), tx + tw / 2, ty + th / 2 + 4);
    });

    // Cum 10d
    ctx.textAlign = "right";
    ctx.fillStyle = row.cum_10d_pct >= 0 ? theme.up : theme.down;
    ctx.font = `700 14px ${mono}`;
    ctx.fillText(fmtSignedPct(row.cum_10d_pct), W - padX - 12, ry + 33);
    ctx.textAlign = "left";
  });

  // Footer
  ctx.fillStyle = theme.ink2;
  ctx.font = `500 11px ${sans}`;
  ctx.fillText(
    "PGC-AI 监管异动安全空间推演矩阵 · 严格按10日100% / 30日200%红线与分位四舍五入测算，仅供盘前推演参考",
    padX,
    H - 16
  );

  const link = document.createElement("a");
  link.download = `PGC-安全空间-${payload.pool_label}-${payload.trade_date}.png`;
  link.href = canvas.toDataURL("image/png");
  link.click();
}
