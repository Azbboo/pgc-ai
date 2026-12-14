import { grid, guessColumns, tableText, type Grid } from "./importTable";

const MAX_SIZE = 6 * 1024 * 1024;
export function checkSize(file: File) {
  if (!file.size || file.size > MAX_SIZE) throw Error("请选择 6 兆以内的非空文件。");
}

export async function openStatement(file: File) {
  checkSize(file);
  if (/\.xlsx$/i.test(file.name)) {
    const { readSheet } = await import("read-excel-file/universal-single-thread");
    const data = await readSheet(await file.arrayBuffer(), 1);
    if (data.length > 201 || data.some((row) => row.length > 100))
      throw Error("请将第一张工作表拆分到每批 200 笔、100 列内。");
    const raw = data.map((row) =>
      row.map((value) => {
        if (!(value instanceof Date)) return String(value ?? "");
        const iso = value.toISOString();
        if (value.getUTCFullYear() < 1901) return iso.slice(11, 19);
        return iso.slice(11, 19) === "00:00:00" ? iso.slice(0, 10) : iso.slice(0, 19);
      })
    );
    const table = grid(raw);
    const map = guessColumns(table.headers);
    const idx = map.code;
    if (idx != null) {
      // Spreadsheet software may have removed the leading zeroes from a numeric security code.
      for (const cells of table.records)
        if (/^[0-9]{1,5}$/.test(cells[idx] ?? "")) cells[idx] = cells[idx].padStart(6, "0");
    }
    return tableText(table);
  }
  if (!/\.(csv|tsv|txt)$/i.test(file.name)) throw Error("请选择表格或纯文本文件。旧版表格可直接复制并粘贴。");
  const bytes = await file.arrayBuffer();
  try {
    return new TextDecoder("utf-8", { fatal: true }).decode(bytes);
  } catch {
    return new TextDecoder("gb18030", { fatal: true }).decode(bytes);
  }
}

/** Recognize a small explicit vocabulary, leaving missing or ambiguous fields for manual review. */
export function notesTable(text: string): Grid {
  if (text.length > 100_000) throw Error("请缩短输入，每次最多 200 笔。");
  const lines = text
    .split(/\r?\n/g)
    .map((l) => l.trim())
    .filter(Boolean);
  if (lines.length > 200) throw Error("每次最多 200 笔。");
  const records = lines.map((line) => {
    const normalized = line.normalize("NFKC").replace(/年|月/g, "-").replace(/日/g, " ").replace(/\s+/g, " ");
    const one = (pattern: RegExp) => {
      const hits = Array.from(normalized.matchAll(pattern));
      return hits.length === 1 ? hits[0][1] : "";
    };
    const code = one(/(?<![0-9])((?:SH|SZ|BJ)?[0-9]{6}(?:\.(?:SH|SZ|BJ))?)(?![0-9])/gi);
    const date = one(/(?<!\d)(\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|\d{8})(?!\d)/g);
    const time = one(/(?<!\d)(\d{1,2}:\d\d(?::\d\d)?)(?!\d)/g);
    const side = one(/(买入|卖出|买(?!入)|卖(?!出)|\bbuy\b|\bsell\b)/gi);
    const qty = one(/(?<![0-9.,+-])([0-9]+)\s*股/g) || one(/(?:数量|股数)\s*[:=]?\s*([0-9]+)(?![0-9.,])/g);
    const price = one(/(?:成交单价|成交价|单价|每股|价格|@)\s*[:=]?\s*([0-9]+(?:\.[0-9]+)?)(?![0-9.])/g);
    const fee = one(/(?:总费用|费用合计|费用)\s*[:=]?\s*([0-9]+(?:\.[0-9]+)?)(?![0-9.])/g);
    return [code, date, time, side, price, qty, fee];
  });
  return grid([["股票代码", "成交日期", "成交时间", "方向", "成交价", "成交数量", "总费用"], ...records]);
}

export async function readImage(file: File, signal: AbortSignal, progress: (value: string) => void) {
  checkSize(file);
  if (!["image/png", "image/jpeg", "image/webp"].includes(file.type)) throw Error("请选择常见截图格式。");
  const bitmap = await createImageBitmap(file);
  const pixels = bitmap.width * bitmap.height;
  bitmap.close();
  if (pixels > 12_000_000) throw Error("截图过大，请先裁出需要识别的成交明细。");
  const { createWorker, OEM, PSM } = await import("tesseract.js");
  signal.throwIfAborted();
  const base = window.location.origin + "/local-reader";
  const worker = await createWorker(["chi_sim", "eng"], OEM.LSTM_ONLY, {
    workerPath: base + "/reader.js",
    corePath: base + "/core.wasm.js",
    langPath: base,
    workerBlobURL: false,
    gzip: true,
    cacheMethod: "none",
    logger: (m) => {
      if (m.status === "recognizing text") progress("识别中 " + Math.round(m.progress * 100) + "%");
    },
    errorHandler: () => {
      /* Handled by the caller. Never forward OCR content to the console. */
    },
  });
  const stop = () => {
    void worker.terminate();
  };
  signal.addEventListener("abort", stop, { once: true });
  try {
    signal.throwIfAborted();
    await worker.setParameters({ tessedit_pageseg_mode: PSM.SINGLE_BLOCK, preserve_interword_spaces: "1" });
    const result = await worker.recognize(file);
    signal.throwIfAborted();
    return result.data.text;
  } finally {
    signal.removeEventListener("abort", stop);
    if (!signal.aborted) await worker.terminate();
  }
}
