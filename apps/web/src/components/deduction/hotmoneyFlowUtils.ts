import type {
  EmotionHeaderData,
  FlowCapitalNode,
  FlowLinkItem,
  OpticTheme,
} from "@/types/terminal";

export function fmtWanShort(wan: number): string {
  const abs = Math.abs(wan);
  const sign = wan >= 0 ? "+" : "-";
  if (abs >= 10000) return `${sign}${(abs / 10000).toFixed(2)}亿`;
  return `${sign}${abs.toFixed(0)}万`;
}

export function fmtAbsWan(wan: number): string {
  const abs = Math.abs(wan);
  if (abs >= 10000) return `${(abs / 10000).toFixed(2)}亿`;
  return `${abs.toFixed(0)}万`;
}

export function paletteForFlowTheme(opticTheme: OpticTheme) {
  const isLight = opticTheme === "daylight";
  return {
    bg: isLight ? "#f4f6fa" : "#070a0f",
    cardBg: isLight ? "#ffffff" : "#0e131c",
    cardBgHover: isLight ? "#f1f5f9" : "#161e2c",
    cardStroke: isLight ? "rgba(15,23,42,0.14)" : "rgba(148,163,184,0.20)",
    ink1: isLight ? "#0f172a" : "#f1f5f9",
    ink2: isLight ? "#475569" : "#94a3b8",
    up: isLight ? "#e11d48" : "#f23645",
    down: isLight ? "#059669" : "#089981",
    gold: isLight ? "#d97706" : "#f59e0b",
    optic: isLight ? "#0284c7" : "#38bdf8",
    purple: isLight ? "#9333ea" : "#c084fc",
    headerBg: isLight ? "#e2e8f0" : "#111827",
  };
}

export type FlowPalette = ReturnType<typeof paletteForFlowTheme>;

export function linkStyle(link: FlowLinkItem, pal: FlowPalette) {
  if (link.auth_grade === "LASA") {
    return { stroke: pal.down, dash: "3 3", label: "拉萨散户" };
  }
  if (link.auth_grade === "MIXED_QUANT") {
    return { stroke: pal.purple, dash: "5 4", label: "量化/混居" };
  }
  if (link.auth_grade === "SPOOF_RISK" || link.auth_grade === "SUSPECT") {
    return { stroke: pal.gold, dash: "6 4", label: link.auth_label };
  }
  if (link.direction === "BUY") {
    return { stroke: pal.up, dash: undefined, label: "真主力主买" };
  }
  return { stroke: pal.down, dash: undefined, label: "主力兑现砸盘" };
}

export function tierColor(tier: string, pal: FlowPalette): string {
  if (tier === "持续主线") return pal.up;
  if (tier === "主线发酵") return pal.gold;
  if (tier === "新启动试错") return pal.optic;
  if (tier === "超跌反抽") return pal.down;
  return pal.ink2;
}

export function capAccentColor(node: FlowCapitalNode, pal: FlowPalette): string {
  if (node.group === "HOT_HIGH") return node.action === "SELL" ? pal.down : pal.up;
  if (node.group === "INST_NORTH") return pal.optic;
  if (node.group === "LASA") return pal.down;
  return node.auth_grade === "MIXED_QUANT" ? pal.purple : pal.gold;
}

export function authShortTag(grade: FlowCapitalNode["auth_grade"]): string {
  if (grade === "HIGH") return "高可信";
  if (grade === "SPOOF_RISK") return "警惕套壳";
  if (grade === "SUSPECT") return "疑似蹭席";
  if (grade === "MIXED_QUANT") return "混居量化";
  if (grade === "LASA") return "拉萨散户";
  return "席位";
}

export async function exportFlowMapSvgToPng(opts: {
  svgEl: SVGSVGElement;
  opticTheme: OpticTheme;
  tradeDate: string;
  emotionHeader: EmotionHeaderData;
}): Promise<void> {
  const { svgEl, opticTheme, tradeDate, emotionHeader } = opts;
  const vb = svgEl.viewBox.baseVal;
  const svgW = vb.width || 980;
  const svgH = vb.height || 520;
  const headerH = 68;
  const footerH = 38;
  const scale = 2;

  const serializer = new XMLSerializer();
  const svgClone = svgEl.cloneNode(true) as SVGSVGElement;
  svgClone.setAttribute("xmlns", "http://www.w3.org/2000/svg");
  svgClone.setAttribute("width", String(svgW));
  svgClone.setAttribute("height", String(svgH));
  const svgStr = serializer.serializeToString(svgClone);
  const blob = new Blob([svgStr], { type: "image/svg+xml;charset=utf-8" });
  const url = URL.createObjectURL(blob);

  await new Promise<void>((resolve, reject) => {
    const img = new Image();
    img.onload = () => {
      try {
        const canvas = document.createElement("canvas");
        canvas.width = svgW * scale;
        canvas.height = (svgH + headerH + footerH) * scale;
        const ctx = canvas.getContext("2d");
        if (!ctx) throw new Error("Canvas context unavailable");
        ctx.scale(scale, scale);

        const pal = paletteForFlowTheme(opticTheme);
        ctx.fillStyle = pal.bg;
        ctx.fillRect(0, 0, svgW, svgH + headerH + footerH);

        ctx.fillStyle = pal.headerBg;
        ctx.fillRect(0, 0, svgW, headerH);
        ctx.fillStyle = pal.ink1;
        ctx.font = "bold 16px 'PingFang SC', 'Microsoft YaHei', sans-serif";
        ctx.fillText(`PGC 游资动向一张图 · ${tradeDate}`, 18, 28);
        ctx.fillStyle = pal.gold;
        ctx.font = "bold 12px 'PingFang SC', 'Microsoft YaHei', sans-serif";
        ctx.fillText(
          `情绪周期：${emotionHeader.stage_label} ${emotionHeader.temperature}°（${emotionHeader.pulse_metrics.feel_tag}） · 明日建议仓位 ≤ ${emotionHeader.position_cap_pct}%`,
          18,
          50
        );

        ctx.drawImage(img, 0, headerH, svgW, svgH);

        ctx.fillStyle = pal.headerBg;
        ctx.fillRect(0, headerH + svgH, svgW, footerH);
        ctx.fillStyle = pal.ink2;
        ctx.font = "11px 'PingFang SC', 'Microsoft YaHei', sans-serif";
        ctx.fillText(
          "图例：红实线 = 高可信真席主买进攻 ｜ 绿实线 = 主力兑现砸盘 ｜ 琥珀虚线 = 疑似蹭席/警惕套壳 ｜ 紫虚线 = 量化/混居席位 ｜ 绿点线 = 拉萨散户接盘",
          18,
          headerH + svgH + 23
        );

        const a = document.createElement("a");
        a.download = `PGC游资动向_${tradeDate}.png`;
        a.href = canvas.toDataURL("image/png");
        a.click();
        resolve();
      } catch (err) {
        reject(err);
      } finally {
        URL.revokeObjectURL(url);
      }
    };
    img.onerror = () => {
      URL.revokeObjectURL(url);
      reject(new Error("SVG 渲染失败"));
    };
    img.src = url;
  });
}
