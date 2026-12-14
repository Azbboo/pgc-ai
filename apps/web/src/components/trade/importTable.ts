import type { ApiMappedFill } from "@pgc-ai/api-contract";
import type { Fill, Journal } from "./journal";

export const columns = {
  code: ["股票代码", "证券代码", "代码", "股票", "标的", "symbol", "code"],
  name: ["股票名称", "证券名称", "名称", "证券简称", "股票简称", "name"],
  date: ["成交日期", "交易日期", "日期", "发生日期", "date"],
  at: ["成交时间", "成交日期时间", "交易时间", "发生时间", "时间", "datetime", "at", "time"],
  side: ["方向", "操作", "买卖标志", "买卖方向", "交易类别", "业务名称", "成交方向", "证券操作", "side"],
  price: ["成交价", "成交价格", "成交单价", "价格", "price"],
  quantity: ["成交数量", "成交股数", "股数", "数量", "quantity", "qty"],
  fee: ["总费用", "费用", "合计费用", "交易费用", "费用合计", "fee"],
  reason: ["理由", "备注", "操作理由", "reason"],
  reference: ["成交编号", "成交单号", "成交序号", "成交号", "reference"],
};
export type Field = keyof typeof columns;
export const fields = Object.keys(columns) as Field[];
export type Mapping = Partial<Record<Field, number>>;
export type Grid = { headers: string[]; records: string[][] };
export type Totals = { count: number; positions: number; cost: number; realized: number; missing: number };
type Detail = Pick<Fill, "symbol" | "name" | "at" | "side" | "quantity" | "reason"> & {
  price: string;
  fee: string | null;
};
export type Preview = {
  lines: { row: number; skipped: boolean; issues: string[]; fill?: Detail | null }[];
  after?: Totals | null;
  before: Totals;
  receipt: string;
  count: number;
  committed: boolean;
  problem: string;
  journal?: Journal;
};

export function guessColumns(headers: string[]) {
  const mapping: Mapping = {};
  headers.forEach((value, i) => {
    const text = value.toLowerCase().replace(/\s|[（(](元|股|北京时间|人民币)[）)]/g, "");
    const key = fields.find((k) => columns[k].includes(text));
    if (key && mapping[key] === undefined) mapping[key] = i;
  });
  return mapping;
}

export function mapRows(table: Grid, mapping: Mapping) {
  if (["code", "at", "side", "price", "quantity"].some((k) => mapping[k as Field] == null))
    throw Error("请对应股票代码、成交时间、方向、成交价和成交数量。");
  const indices = Object.values(mapping).filter((i) => i != null);
  if (new Set(indices).size !== indices.length) throw Error("同一列只能用一次，请重新对应。");
  return table.records.map((cells, i) => {
    const read = (key: Field) => cells[mapping[key] ?? -1]?.trim() ?? "";
    const row: ApiMappedFill = {};
    for (const key of fields) {
      if (key === "date") continue;
      row[key] = read(key);
      if (row[key]!.length > (key === "reason" ? 500 : 80))
        throw Error("第 " + (i + 1) + " 笔的" + columns[key][0] + "过长。");
    }
    if (mapping.date != null) row.at = read("date") + " " + read("at");
    return row;
  });
}

export function grid(rows: string[][]): Grid {
  const [headers, ...records] = rows.filter((row) => row.some((v) => v.trim()));
  if (!headers || !records.length) throw Error("首行应为列名，其后至少有一笔成交。");
  if (records.length > 200 || headers.length > 100) throw Error("每批最多 200 笔、100 列，请分批导入。");
  if (records.some((row) => row.length > headers.length))
    throw Error("有记录比表头多出列，请核对分隔符和千分位逗号。");
  return { headers, records };
}

/** Commas and line breaks are preserved in quoted fields. Never evaluate spreadsheet expressions. */
export function parseTable(raw: string): Grid {
  if (raw.length > 1_000_000) throw Error("文本较长，请分批粘贴。");
  const text = raw
    .replace(/^\uFEFF/, "")
    .replace(/\r\n?/g, "\n")
    .replace(/^\n+/, "");
  const header = text.split("\n", 1)[0] ?? "";
  const separator = header.includes("\t")
    ? "\t"
    : header.includes(",")
      ? ","
      : header.includes("，")
        ? "，"
        : ";";
  const rows: string[][] = [];
  let row: string[] = [],
    value = "",
    quoted = false,
    closed = false;
  for (let i = 0; i <= text.length; i++) {
    const c = text[i] ?? "\n";
    if (quoted) {
      if (c !== '"') value += c;
      else if (text[i + 1] === '"') {
        value += '"';
        i++;
      } else {
        quoted = false;
        closed = true;
      }
    } else if (c === separator || c === "\n") {
      row.push(value.trim());
      if (row.length > 100) throw Error("列数过多，请核对分隔符。");
      value = "";
      closed = false;
      if (c === "\n") {
        if (row.some(Boolean)) rows.push(row);
        row = [];
        if (rows.length > 201) throw Error("每批最多 200 笔，请分批导入。");
      }
    } else if (closed && c.trim()) throw Error("引号后的字段不完整，请核对原文件。");
    else if (c === '"' && !value.trim()) {
      quoted = true;
      value = "";
    } else value += c;
  }
  if (quoted) throw Error("文本引号未闭合，请检查后再试。");
  return grid(rows);
}

export function tableText(table: Grid) {
  const cell = (s: string) => (/["\t\n\r]/.test(s) ? '"' + s.replaceAll('"', '""') + '"' : s);
  return [table.headers, ...table.records].map((row) => row.map(cell).join("\t")).join("\n");
}

export function personalBatches(fills: Fill[]) {
  const groups = new Map<string, Fill[]>();
  for (const fill of fills) {
    if (!fill.batch) continue;
    const group = groups.get(fill.batch) ?? [];
    group.push(fill);
    groups.set(fill.batch, group);
  }
  return Array.from(groups.entries())
    .map(([batch, rows]) => ({
      batch,
      count: rows.length,
      first: rows[0],
      last: rows[rows.length - 1],
      lastSeq: Math.max(...rows.map((r) => r.seq)),
    }))
    .sort((a, b) => b.lastSeq - a.lastSeq);
}
