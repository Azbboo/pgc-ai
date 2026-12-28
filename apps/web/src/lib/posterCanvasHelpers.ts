/**
 * Pure Canvas 2D helpers for stockDiagnosisPoster.ts:
 * - Non-empty pixel verification to reject unpainted 300x150 transparent canvases
 * - Rounded rect & multi-line CJK-safe text wrapping
 */

export function drawRoundedRect(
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

export function wrapMultilineText(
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

/**
 * Verifies a screenshot canvas has positive dimensions AND at least one visible
 * non-transparent pixel (alpha > 0), preventing default unpainted 300x150 canvases
 * from being treated as valid K-line captures.
 */
export function hasVisibleCanvasPixels(
  canvas: HTMLCanvasElement | null | undefined
): boolean {
  if (!canvas) return false;
  const w = Number(canvas.width);
  const h = Number(canvas.height);
  if (!Number.isFinite(w) || !Number.isFinite(h) || w <= 0 || h <= 0) return false;
  if (typeof canvas.getContext !== "function") return true;

  try {
    const ctx = canvas.getContext("2d");
    if (!ctx || typeof ctx.getImageData !== "function") return true;
    const iw = Math.floor(w);
    const ih = Math.floor(h);
    if (iw * ih <= 60_000) {
      const data = ctx.getImageData(0, 0, iw, ih).data;
      for (let i = 3; i < data.length; i += 4) {
        if (data[i] > 0) return true;
      }
      return false;
    }
    const cols = 16;
    const rows = 16;
    for (let r = 0; r < rows; r++) {
      const y = Math.min(ih - 1, Math.floor(((r + 0.5) * ih) / rows));
      for (let c = 0; c < cols; c++) {
        const x = Math.min(iw - 1, Math.floor(((c + 0.5) * iw) / cols));
        const px = ctx.getImageData(x, y, 1, 1).data;
        if (px[3] > 0) return true;
      }
    }
    return false;
  } catch {
    // Cross-origin tainted or restricted context: allow drawImage attempt with try/finally fallback.
    return true;
  }
}
