/** High-DPI (2x Retina) SVG-to-PNG exporter for optical darkroom data visualizations. */
export function exportSvgToPng(
  svgEl: SVGSVGElement | null,
  filename: string,
  backgroundHex: string
): Promise<boolean> {
  return new Promise((resolve) => {
    if (!svgEl || typeof window === "undefined") {
      resolve(false);
      return;
    }
    try {
      const rect = svgEl.getBoundingClientRect();
      const vb = svgEl.viewBox.baseVal;
      const width = Math.max(320, Math.round(vb && vb.width > 0 ? vb.width : rect.width));
      const height = Math.max(220, Math.round(vb && vb.height > 0 ? vb.height : rect.height));

      const clone = svgEl.cloneNode(true) as SVGSVGElement;
      clone.setAttribute("xmlns", "http://www.w3.org/2000/svg");
      clone.setAttribute("width", String(width));
      clone.setAttribute("height", String(height));

      const serialized = new XMLSerializer().serializeToString(clone);
      const blob = new Blob([serialized], { type: "image/svg+xml;charset=utf-8" });
      const url = URL.createObjectURL(blob);

      const img = new Image();
      img.onload = () => {
        try {
          const scale = 2;
          const canvas = document.createElement("canvas");
          canvas.width = width * scale;
          canvas.height = height * scale;
          const ctx = canvas.getContext("2d");
          if (!ctx) {
            URL.revokeObjectURL(url);
            resolve(false);
            return;
          }
          ctx.scale(scale, scale);
          ctx.fillStyle = backgroundHex;
          ctx.fillRect(0, 0, width, height);
          ctx.drawImage(img, 0, 0, width, height);

          const pngUrl = canvas.toDataURL("image/png");
          const a = document.createElement("a");
          a.href = pngUrl;
          a.download = filename.endsWith(".png") ? filename : `${filename}.png`;
          document.body.appendChild(a);
          a.click();
          document.body.removeChild(a);
          URL.revokeObjectURL(url);
          resolve(true);
        } catch {
          URL.revokeObjectURL(url);
          resolve(false);
        }
      };
      img.onerror = () => {
        URL.revokeObjectURL(url);
        resolve(false);
      };
      img.src = url;
    } catch {
      resolve(false);
    }
  });
}

/** Render an SVG element to a 2x Retina PNG download with a branded header banner. */
export async function exportSvgElementToPng(opts: {
  svgEl: SVGSVGElement;
  fallbackW: number;
  fallbackH: number;
  headerH: number;
  bgFill: string;
  title: string;
  titleColor: string;
  subtitle: string;
  subtitleColor: string;
  filename: string;
  errorLabel?: string;
}): Promise<void> {
  const {
    svgEl,
    fallbackW,
    fallbackH,
    headerH,
    bgFill,
    title,
    titleColor,
    subtitle,
    subtitleColor,
    filename,
    errorLabel = "SVG 导出失败",
  } = opts;

  const vb = svgEl.viewBox.baseVal;
  const svgW = vb.width || fallbackW;
  const svgH = vb.height || fallbackH;
  const scale = 2;

  const clone = svgEl.cloneNode(true) as SVGSVGElement;
  clone.setAttribute("xmlns", "http://www.w3.org/2000/svg");
  clone.setAttribute("width", String(svgW));
  clone.setAttribute("height", String(svgH));
  const str = new XMLSerializer().serializeToString(clone);
  const blob = new Blob([str], { type: "image/svg+xml;charset=utf-8" });
  const url = URL.createObjectURL(blob);

  await new Promise<void>((resolve, reject) => {
    const img = new Image();
    img.onload = () => {
      try {
        const canvas = document.createElement("canvas");
        canvas.width = svgW * scale;
        canvas.height = (svgH + headerH) * scale;
        const ctx = canvas.getContext("2d");
        if (!ctx) throw new Error("Canvas unavailable");
        ctx.scale(scale, scale);
        ctx.fillStyle = bgFill;
        ctx.fillRect(0, 0, svgW, svgH + headerH);
        ctx.fillStyle = titleColor;
        ctx.font = "bold 15.5px 'PingFang SC', 'Microsoft YaHei', sans-serif";
        ctx.fillText(title, 18, 24);
        ctx.fillStyle = subtitleColor;
        ctx.font = "600 11px 'PingFang SC', 'Microsoft YaHei', sans-serif";
        ctx.fillText(subtitle, 18, 42);
        ctx.drawImage(img, 0, headerH, svgW, svgH);
        const a = document.createElement("a");
        a.download = filename;
        a.href = canvas.toDataURL("image/png");
        a.click();
        resolve();
      } catch (e) {
        reject(e);
      } finally {
        URL.revokeObjectURL(url);
      }
    };
    img.onerror = () => {
      URL.revokeObjectURL(url);
      reject(new Error(errorLabel));
    };
    img.src = url;
  });
}
