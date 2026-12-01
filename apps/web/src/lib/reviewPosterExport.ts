import type { HotmoneyReviewPayload, OpticTheme } from "@/types/terminal";

function wrapText(
  ctx: CanvasRenderingContext2D,
  text: string,
  maxWidth: number,
  maxLines: number
): string[] {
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

function fmtSignedPct(v: number): string {
  return `${v >= 0 ? "+" : ""}${v.toFixed(2)}%`;
}

function fmtWanLabel(wan: number): string {
  const abs = Math.abs(wan);
  const sign = wan >= 0 ? "+" : "-";
  if (abs >= 10000) return `${sign}${(abs / 10000).toFixed(2)}亿`;
  return `${sign}${Math.round(abs)}万`;
}

/**
 * Generates and downloads a 2x Retina Optical-Darkroom 《PGC 当日游资复盘战报》 PNG poster.
 * Pure browser Canvas — zero external dependencies, 100% pure A-share trader Chinese terminology.
 */
export function exportDailyReviewPoster(
  panoramic: HotmoneyReviewPayload,
  sopPicks: string[],
  opticTheme: OpticTheme
): void {
  const isLight = opticTheme === "daylight";
  const pal = isLight
    ? {
        bg: "#f4f6fa",
        panel: "#ffffff",
        subtle: "#eef2f7",
        line: "rgba(15,23,42,0.12)",
        ink1: "#0f172a",
        ink2: "#475569",
        up: "#e11d48",
        down: "#059669",
        gold: "#d97706",
        optic: "#0284c7",
      }
    : {
        bg: "#070a0f",
        panel: "#0e1420",
        subtle: "#151e2e",
        line: "rgba(148,163,184,0.16)",
        ink1: "#f1f5f9",
        ink2: "#94a3b8",
        up: "#f23645",
        down: "#089981",
        gold: "#f59e0b",
        optic: "#38bdf8",
      };

  const eh = panoramic.emotion_header;
  const pm = eh.pulse_metrics;
  const mainlines = panoramic.mainline_and_height.mainlines.slice(0, 4);
  const dragons = panoramic.mainline_and_height.height_battle.space_dragons.slice(0, 4);
  const traders = panoramic.dragon_tiger.active_traders
    .filter((t) => t.auth_grade === "HIGH")
    .slice(0, 4);

  const W = 960;
  const H = 1120;
  const scale = 2;

  const canvas = document.createElement("canvas");
  canvas.width = W * scale;
  canvas.height = H * scale;
  const ctx = canvas.getContext("2d");
  if (!ctx) return;
  ctx.scale(scale, scale);

  const sans = "'Plus Jakarta Sans', 'PingFang SC', 'Microsoft YaHei', sans-serif";
  const mono = "'JetBrains Mono', ui-monospace, monospace";

  // 1. Background + Subtle Mood Glow
  ctx.fillStyle = pal.bg;
  ctx.fillRect(0, 0, W, H);
  const glowColor =
    eh.stage_key === "climax" || eh.stage_key === "ferment"
      ? "rgba(242,54,69,0.14)"
      : eh.stage_key === "start"
      ? "rgba(245,158,11,0.14)"
      : "rgba(56,189,248,0.13)";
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
  ctx.fillText(`PGC 游资盘后复盘战报 · ${panoramic.trade_date}`, 36, 52);

  ctx.fillStyle = pal.gold;
  ctx.font = `700 14px ${mono}`;
  ctx.textAlign = "right";
  ctx.fillText(`明日仓位上限 ≤ ${eh.position_cap_pct}%`, W - 36, 48);
  ctx.textAlign = "left";

  ctx.fillStyle = pal.ink2;
  ctx.font = `500 13px ${sans}`;
  ctx.fillText(
    `情绪周期：${eh.stage_label} ${eh.temperature}°（${pm.feel_tag}） · ${eh.inflection_tag}`,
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
    ctx.stroke();
  };

  drawCard(36, 98, W - 72, 74);
  ctx.fillStyle = pal.up;
  ctx.fillRect(36, 112, 4, 46);
  ctx.fillStyle = pal.ink1;
  ctx.font = `700 14px ${sans}`;
  const oneLines = wrapText(ctx, `老手定调：${eh.one_liner}`, W - 110, 2);
  oneLines.forEach((ln, idx) => ctx.fillText(ln, 54, 128 + idx * 24));

  // 4. 6 Tactile Market Pulse Tiles
  const tiles = [
    { label: "涨停 / 跌停", val: `${pm.zt_count} / ${pm.dt_count}`, col: pal.up },
    { label: "炸板率", val: `${pm.break_rate_pct.toFixed(1)}%`, col: pm.break_rate_pct >= 30 ? pal.down : pal.gold },
    { label: "全市场成交", val: `${(pm.turnover_yi / 10000).toFixed(2)}万亿`, col: pal.ink1 },
    { label: "最高连板", val: `${pm.max_board}板`, col: pal.up },
    { label: "红盘赚钱比", val: `${pm.red_ratio_pct.toFixed(0)}%`, col: pm.red_ratio_pct >= 50 ? pal.up : pal.down },
    { label: "昨日涨停溢价", val: fmtSignedPct(pm.yes_zt_avg_pct), col: pm.yes_zt_avg_pct >= 0 ? pal.up : pal.down },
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
    ctx.fillText(t.val, tx + 12, 236);
  });

  // 5. Left Column: Top 4 Multi-Day Mainlines | Right Column: Space Dragons & High-Conf Hot-Money
  const secY = 272;
  const leftW = 528;
  const rightX = 36 + leftW + 18;
  const rightW = W - 72 - leftW - 18;

  ctx.fillStyle = pal.ink1;
  ctx.font = `800 15px ${sans}`;
  ctx.fillText("一、多日主线与反抽辨伪（10日趋势定性）", 36, secY);
  ctx.fillText("二、空间高度标杆", rightX, secY);

  let ly = secY + 16;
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
    const roleStr = ml.roles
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
    ctx.fillText("当日无高连板空间标杆", rightX + 16, ry + 46);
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
        `首封 ${d.first_time} · 开板${d.open_times}次 · 封单${d.fd_amount_yi.toFixed(1)}亿 · ${d.industry}`,
        rightX + 14,
        ry + 48
      );
      ry += 72;
    });
  }

  // Right Lower: High-Confidence Hot-Money Seats
  ry += 12;
  ctx.fillStyle = pal.ink1;
  ctx.font = `800 15px ${sans}`;
  ctx.fillText("三、高可信真游资席位主攻", rightX, ry);
  ry += 14;

  if (traders.length === 0) {
    drawCard(rightX, ry, rightW, 80);
    ctx.fillStyle = pal.ink2;
    ctx.font = `500 12px ${sans}`;
    ctx.fillText("当日龙虎榜以机构/量化博弈为主", rightX + 16, ry + 44);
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

      const stStr = tr.stocks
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
  ctx.fillText("四、明日博弈推演与核心关注池", 52, footY + 28);

  const scriptLine =
    panoramic.play_script.headline ||
    panoramic.play_script.market_read ||
    "去弱留强，严守仓位与 09:25 竞价锚";
  ctx.fillStyle = pal.ink1;
  ctx.font = `600 12.5px ${sans}`;
  wrapText(ctx, scriptLine, W - 110, 2).forEach((ln, idx) =>
    ctx.fillText(ln, 52, footY + 54 + idx * 20)
  );

  const picksText =
    sopPicks.length > 0
      ? `明日计划关注：${sopPicks.slice(0, 8).join("   ")}`
      : "明日计划关注：请在复盘页点击「+计划」锁定核心标的";
  ctx.fillStyle = pal.gold;
  ctx.font = `700 12px ${mono}`;
  ctx.fillText(picksText, 52, footY + 102);

  // Footer Brand Watermark
  ctx.fillStyle = pal.ink2;
  ctx.font = `500 11px ${sans}`;
  ctx.fillText(
    "PGC-AI 实盘看盘与游资复盘终端 · 数据仅供个人复盘推演，严守止损纪律",
    36,
    H - 34
  );
  ctx.textAlign = "right";
  ctx.font = `600 11px ${mono}`;
  ctx.fillText(`生成日期 ${panoramic.trade_date}`, W - 36, H - 34);

  const link = document.createElement("a");
  link.download = `PGC游资复盘战报_${panoramic.trade_date}.png`;
  link.href = canvas.toDataURL("image/png");
  link.click();
}
