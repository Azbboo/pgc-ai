import { hasCompleteFocusTiers } from "@/components/deduction/reviewGuards";
import { modelCap, reviewMetric } from "@/lib/reviewMetric";
import { getThemeColors } from "@/lib/themeColors";
import type { ColorScheme, HotmoneyReviewPayload, OpticTheme } from "@/types/terminal";

function wrapText(ctx: CanvasRenderingContext2D, text: string, maxWidth: number, maxLines: number): string[] {
  const chars = Array.from(text || "");
  const lines: string[] = [];
  let cur = "";
  for (const ch of chars) {
    const test = cur + ch;
    if (ctx.measureText(test).width > maxWidth && cur) {
      lines.push(cur);
      cur = ch;
      if (lines.length >= maxLines) break;
    } else {
      cur = test;
    }
  }
  if (cur && lines.length < maxLines) lines.push(cur);
  if (lines.length === maxLines && chars.join("").length > lines.join("").length) {
    lines[maxLines - 1] = `${lines[maxLines - 1].slice(0, -1)}…`;
  }
  return lines;
}

function fmtSignedPct(v: number | null | undefined): string {
  if (typeof v !== "number" || !Number.isFinite(v)) return "—";
  return `${v > 0 ? "+" : ""}${v.toFixed(2)}%`;
}

function fmtWanLabel(wan: number): string {
  if (!Number.isFinite(wan)) return "待补";
  const abs = Math.abs(wan);
  const sign = wan >= 0 ? "+" : "-";
  if (abs >= 10000) return `${sign}${(abs / 10000).toFixed(2)}亿`;
  return `${sign}${Math.round(abs)}万`;
}

/**
 * Generates and downloads a 2x Retina Optical-Darkroom 《PGC 当日游资复盘战报》 PNG poster.
 * Pure browser Canvas — zero external dependencies, 100% pure A-share trader Chinese terminology.
 */
export function renderDailyReviewPoster(
  panoramic: HotmoneyReviewPayload,
  sopPicks: string[],
  opticTheme: OpticTheme,
  colorScheme: ColorScheme = "red-up"
): HTMLCanvasElement {
  const theme = getThemeColors(opticTheme, colorScheme);
  const isLight = theme.isLight;
  const pal = {
    bg: theme.bgApp,
    panel: isLight ? "#ffffff" : "#0e1420",
    subtle: isLight ? "#eef2f7" : "#151e2e",
    line: isLight ? "rgba(15,23,42,0.12)" : "rgba(148,163,184,0.16)",
    ink1: theme.ink1,
    ink2: theme.ink2,
    up: theme.up,
    down: theme.down,
    gold: theme.gold,
    optic: theme.optic,
    upRgba: theme.upRgba,
    goldRgba: theme.goldRgba,
    opticRgba: theme.opticRgba,
  };

  const eh = panoramic.emotion_header ?? ({} as HotmoneyReviewPayload["emotion_header"]);
  const pm = eh.pulse_metrics ?? ({} as HotmoneyReviewPayload["emotion_header"]["pulse_metrics"]);
  const mainlines = (panoramic.mainline_and_height?.mainlines ?? []).slice(0, 4);
  const dragons = (panoramic.mainline_and_height?.height_battle?.space_dragons ?? []).slice(0, 4);
  const traders = (panoramic.dragon_tiger?.active_traders ?? []).filter((t) => t.auth_grade === "HIGH").slice(0, 4);
  const focus = panoramic.focus_watchlist;
  const archiveUnavailable =
    !focus ||
    focus.risk_status !== "READY" ||
    focus.risk_version !== 2 ||
    !hasCompleteFocusTiers(focus) ||
    ["NOT_PUBLISHED", "UNAVAILABLE", "UNARCHIVED"].includes(String(focus.ai_judge?.status ?? ""));

  const W = 960;
  // Size the poster to the observations actually available for this day.
  const leftHeight = mainlines.length
    ? mainlines.length * 146
    : Math.min(6, panoramic.industry_sample?.length ?? 0) * 96;
  const rightHeight =
    (dragons.length ? dragons.length * 72 : 98) + 26 + (traders.length ? traders.length * 70 : 88);
  const H = 308 + Math.max(leftHeight, rightHeight) + 188;
  const scale = 2;

  const canvas = document.createElement("canvas");
  canvas.width = W * scale;
  canvas.height = H * scale;
  const ctx = canvas.getContext("2d");
  if (!ctx) throw new Error("无法生成战报");
  ctx.scale(scale, scale);

  const sans = "'Plus Jakarta Sans', 'PingFang SC', 'Microsoft YaHei', sans-serif";
  const mono = "'JetBrains Mono', ui-monospace, monospace";

  // 1. Background + Subtle Mood Glow
  ctx.fillStyle = pal.bg;
  ctx.fillRect(0, 0, W, H);
  const glowColor =
    eh.stage_key === "climax" || eh.stage_key === "ferment"
      ? pal.upRgba(0.14)
      : eh.stage_key === "start"
        ? pal.goldRgba(0.14)
        : pal.opticRgba(0.13);
  const rad = ctx.createRadialGradient(180, 40, 10, 180, 40, 420);
  rad.addColorStop(0, glowColor);
  rad.addColorStop(1, "transparent");
  ctx.fillStyle = rad;
  ctx.fillRect(0, 0, W, 380);

  // Top 4px Signature Mood Bar
  const topGrad = ctx.createLinearGradient(0, 0, W, 0);
  topGrad.addColorStop(0, pal.up);
  topGrad.addColorStop(0.5, pal.gold);
  topGrad.addColorStop(1, pal.optic);
  ctx.fillStyle = topGrad;
  ctx.fillRect(0, 0, W, 4);

  // 2. Brand Header
  ctx.fillStyle = pal.ink1;
  ctx.font = `800 24px ${sans}`;
  ctx.fillText(`PGC  盘后复盘 · ${panoramic.trade_date}`, 36, 52);

  ctx.fillStyle = pal.gold;
  ctx.font = `700 14px ${mono}`;
  ctx.textAlign = "right";
  ctx.fillText(modelCap(eh.position_cap_pct), W - 36, 48);
  ctx.textAlign = "left";

  ctx.fillStyle = pal.ink2;
  ctx.font = `500 13px ${sans}`;
  ctx.fillText(
    `情绪周期　${eh.stage_label || "待核"} ${reviewMetric(eh.temperature, 0, "°")}（${pm.feel_tag || "待核"}） · ${eh.inflection_tag || "待核"}`,
    36,
    78
  );

  // 3. Veteran 1-Liner Verdict Card
  const drawCard = (x: number, y: number, w: number, h: number, fill = pal.panel) => {
    ctx.fillStyle = fill;
    ctx.strokeStyle = pal.line;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.roundRect(x, y, w, h, 12);
    ctx.fill();
  };

  drawCard(36, 98, W - 72, 74);
  ctx.fillStyle = pal.up;
  ctx.fillRect(36, 112, 4, 46);
  ctx.fillStyle = pal.ink1;
  ctx.font = `700 14px ${sans}`;
  const headlineText = archiveUnavailable
    ? `归档状态　${focus?.ai_judge?.note || "收盘归档暂未发布或不可用，暂停筛选及风险判断。"}`
    : `收盘记录　${eh.one_liner || "当日收盘记录待核对。"}`;
  const oneLines = wrapText(ctx, headlineText, W - 110, 2);
  oneLines.forEach((ln, idx) => ctx.fillText(ln, 54, 128 + idx * 24));

  // 4. 6 Tactile Market Pulse Tiles
  const tiles = [
    { label: "涨停 / 跌停", val: `${reviewMetric(pm.zt_count)} / ${reviewMetric(pm.dt_count)}`, col: pal.up },
    {
      label: "炸板率",
      val: `${reviewMetric(pm.break_rate_pct, 1, "%")}`,
      col: pm.break_rate_pct != null && pm.break_rate_pct >= 30 ? pal.down : pal.gold,
    },
    {
      label: "全市场成交",
      val:
        pm.turnover_yi != null && pm.turnover_yi >= 10000
          ? reviewMetric(pm.turnover_yi, 2, "万亿", false, 10000)
          : reviewMetric(pm.turnover_yi, 0, "亿"),
      col: pal.ink1,
    },
    { label: "最高连板", val: reviewMetric(pm.max_board, 0, "板"), col: pal.up },
    {
      label: "上涨占比",
      val: `${reviewMetric(pm.red_ratio_pct, 0, "%")}`,
      col: pm.red_ratio_pct != null && pm.red_ratio_pct >= 50 ? pal.up : pal.down,
    },
    {
      label: "昨涨停反馈",
      val: reviewMetric(pm.yes_zt_avg_pct, 2, "%", true),
      col: pm.yes_zt_avg_pct != null && pm.yes_zt_avg_pct >= 0 ? pal.up : pal.down,
    },
  ];
  const tileW = (W - 72 - 50) / 6;
  tiles.forEach((t, idx) => {
    const tx = 36 + idx * (tileW + 10);
    drawCard(tx, 188, tileW, 64, pal.subtle);
    ctx.fillStyle = pal.ink2;
    ctx.font = `500 11px ${sans}`;
    ctx.fillText(t.label, tx + 12, 210);
    ctx.fillStyle = t.col;
    ctx.font = `800 17px ${mono}`;
    ctx.fillText(t.val, tx + 12, 236, tileW - 24);
  });

  // 5. Left Column: Top 4 Multi-Day Mainlines | Right Column: Space Dragons & High-Conf Hot-Money
  const secY = 282;
  const leftW = 528;
  const rightX = 36 + leftW + 18;
  const rightW = W - 72 - leftW - 18;

  ctx.fillStyle = pal.ink1;
  ctx.font = `800 15px ${sans}`;
  ctx.fillText(mainlines.length ? "市场主线" : "行业表现  ·  按当前行业分类", 36, secY);
  ctx.fillText("连板高度", rightX, secY);

  let ly = secY + 16;
  if (!mainlines.length) {
    const sectors = panoramic.industry_sample?.slice(0, 6) ?? [];
    if (sectors.length === 0) {
      ctx.fillStyle = pal.ink2;
      ctx.font = `500 13px ${sans}`;
      ctx.fillText("当日缺少可核对的题材及行业记录", 36, ly + 32);
    }
    sectors.forEach((item, i) => {
      drawCard(36, ly, leftW, 84);
      ctx.fillStyle = pal.ink1;
      ctx.font = `700 15px ${sans}`;
      ctx.fillText(i + 1 + "　" + item.name, 52, ly + 27, 245);
      ctx.textAlign = "right";
      ctx.font = `700 14px ${mono}`;
      ctx.fillStyle = item.change > 0 ? pal.up : item.change < 0 ? pal.down : pal.ink2;
      ctx.fillText(fmtSignedPct(item.change), leftW + 20, ly + 27);
      ctx.textAlign = "left";
      ctx.fillStyle = pal.ink2;
      ctx.font = `500 12px ${sans}`;
      ctx.fillText(item.rise + " / " + item.total + " 家上涨", 52, ly + 59);
      ctx.fillText(
        item.leaders
          .slice(0, 3)
          .map((s) => s.name + " " + fmtSignedPct(s.pct_chg))
          .join("　"),
        180,
        ly + 59,
        leftW - 160
      );
      ly += 96;
    });
  }

  mainlines.forEach((ml) => {
    drawCard(36, ly, leftW, 134);
    const tierCol =
      ml.tier_tag === "持续主线"
        ? pal.up
        : ml.tier_tag === "主线发酵"
          ? pal.gold
          : ml.tier_tag === "超跌反抽"
            ? pal.down
            : pal.optic;

    ctx.fillStyle = tierCol;
    ctx.fillRect(36, ly + 12, 4, 24);
    ctx.fillStyle = pal.ink1;
    ctx.font = `800 15px ${sans}`;
    ctx.fillText(`${ml.rank}. ${ml.theme_name}`, 50, ly + 29);

    ctx.fillStyle = tierCol;
    ctx.font = `700 11px ${sans}`;
    ctx.fillText(`[${ml.tier_tag} · ${ml.trend_pos}]`, 210, ly + 28);

    ctx.textAlign = "right";
    ctx.fillStyle = ml.pct_chg >= 0 ? pal.up : pal.down;
    ctx.font = `700 13px ${mono}`;
    ctx.fillText(`${fmtSignedPct(ml.pct_chg)}  ${ml.zt_count}涨停`, 36 + leftW - 14, ly + 29);
    ctx.textAlign = "left";

    if (ml.trend_evidence) {
      ctx.fillStyle = pal.ink2;
      ctx.font = `600 11px ${mono}`;
      ctx.fillText(
        `5日 ${fmtSignedPct(ml.trend_evidence.cum_5d_pct)}  |  10日 ${fmtSignedPct(
          ml.trend_evidence.cum_10d_pct
        )}  |  近5日前排 ${ml.trend_evidence.top_days_5d}天`,
        50,
        ly + 54
      );
    }

    // Top 2 roles
    const roleStr = (ml.roles ?? [])
      .slice(0, 3)
      .map((r) => `${r.role}·${r.name}(${fmtSignedPct(r.pct_chg)})`)
      .join("   ");
    ctx.fillStyle = pal.optic;
    ctx.font = `600 11.5px ${sans}`;
    const roleLines = wrapText(ctx, roleStr || "板块轮动观察", leftW - 30, 1);
    ctx.fillText(roleLines[0] || "", 50, ly + 80);

    ctx.fillStyle = pal.ink2;
    ctx.font = `500 11px ${sans}`;
    const sumLines = wrapText(ctx, ml.battle_summary, leftW - 30, 2);
    sumLines.forEach((ln, idx) => ctx.fillText(ln, 50, ly + 102 + idx * 17));

    ly += 146;
  });

  // Right Upper: Space Dragons
  let ry = secY + 16;
  if (dragons.length === 0) {
    drawCard(rightX, ry, rightW, 84);
    ctx.fillStyle = pal.ink2;
    ctx.font = `500 12px ${sans}`;
    ctx.fillText("当日缺少可核对的高连板记录", rightX + 16, ry + 46);
    ry += 98;
  } else {
    dragons.forEach((d) => {
      drawCard(rightX, ry, rightW, 64);
      ctx.fillStyle = pal.up;
      ctx.font = `800 13px ${mono}`;
      ctx.fillText(`${d.boards}板`, rightX + 14, ry + 26);
      ctx.fillStyle = pal.ink1;
      ctx.font = `800 14px ${sans}`;
      ctx.fillText(d.name, rightX + 56, ry + 26);
      ctx.fillStyle = pal.gold;
      ctx.font = `700 11px ${sans}`;
      ctx.textAlign = "right";
      ctx.fillText(d.seal_quality, rightX + rightW - 14, ry + 26);
      ctx.textAlign = "left";

      ctx.fillStyle = pal.ink2;
      ctx.font = `500 11px ${mono}`;
      ctx.fillText(
        `首封 ${d.first_time} · 开板${d.open_times}次 · 封单${reviewMetric(d.fd_amount_yi, 1, "亿")} · ${d.industry}`,
        rightX + 14,
        ry + 48,
        rightW - 28
      );
      ry += 72;
    });
  }

  // Right Lower: High-Confidence Hot-Money Seats
  ry += 12;
  ctx.fillStyle = pal.ink1;
  ctx.font = `800 15px ${sans}`;
  ctx.fillText("活跃席位", rightX, ry);
  ry += 14;

  if (traders.length === 0) {
    drawCard(rightX, ry, rightW, 80);
    ctx.fillStyle = pal.ink2;
    ctx.font = `500 12px ${sans}`;
    ctx.fillText("暂无符合展示条件的席位记录", rightX + 16, ry + 44);
  } else {
    traders.forEach((tr) => {
      drawCard(rightX, ry, rightW, 62);
      ctx.fillStyle = pal.ink1;
      ctx.font = `800 13.5px ${sans}`;
      ctx.fillText(tr.name, rightX + 14, ry + 24);

      ctx.textAlign = "right";
      ctx.fillStyle = tr.net_buy_wan >= 0 ? pal.up : pal.down;
      ctx.font = `700 12.5px ${mono}`;
      ctx.fillText(`${tr.action_tag} ${fmtWanLabel(tr.net_buy_wan)}`, rightX + rightW - 14, ry + 24);
      ctx.textAlign = "left";

      const stStr = (tr.stocks ?? [])
        .slice(0, 3)
        .map((s) => `${s.name}(${fmtWanLabel(s.net_wan)})`)
        .join(" · ");
      ctx.fillStyle = pal.ink2;
      ctx.font = `500 11px ${sans}`;
      const ln = wrapText(ctx, stStr, rightW - 28, 1)[0] || "";
      ctx.fillText(ln, rightX + 14, ry + 46);
      ry += 70;
    });
  }

  // 6. Bottom Tomorrow Plan Strip
  const footY = H - 188;
  drawCard(36, footY, W - 72, 120);
  ctx.fillStyle = pal.optic;
  ctx.font = `800 14px ${sans}`;
  ctx.fillText("次日观察", 52, footY + 28);

  const scriptLine = archiveUnavailable
    ? focus?.ai_judge?.note || "收盘归档暂不可用，暂停筛选及风险判断。"
    : panoramic.play_script?.headline || panoramic.play_script?.market_read || "当日缺少可核对的观察条件。";
  ctx.fillStyle = pal.ink1;
  ctx.font = `600 12.5px ${sans}`;
  wrapText(ctx, scriptLine, W - 110, 2).forEach((ln, idx) => ctx.fillText(ln, 52, footY + 54 + idx * 20));

  const picksText =
    sopPicks.length > 0
      ? `个人明日观察　${sopPicks.slice(0, 8).join("   ")}`
      : pm.coverage_note || "未附个人观察名单";
  ctx.fillStyle = pal.gold;
  ctx.font = `700 12px ${mono}`;
  ctx.fillText(picksText, 52, footY + 102, W - 112);

  // Footer Brand Watermark
  ctx.fillStyle = pal.ink2;
  ctx.font = `500 11px ${sans}`;
  ctx.fillText("PGC-AI · 仅供个人复盘，缺失数据标为待补", 36, H - 34);
  ctx.textAlign = "right";
  ctx.font = `600 11px ${mono}`;
  ctx.fillText(`复盘日期 ${panoramic.trade_date}`, W - 36, H - 34);

  return canvas;
}
