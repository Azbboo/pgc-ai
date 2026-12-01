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
