import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { columns, fields, type Grid, type Mapping } from "./importTable";
import css from "./TradeDesk.module.css";

export function ImportMapping({
  data,
  mapping,
  assign,
  change,
  raw,
}: {
  data: Grid;
  mapping: Mapping;
  assign: (next: Mapping) => void;
  change: (table: Grid) => void;
  raw?: string[];
}) {
  const selected = fields.filter((field) => mapping[field] != null);
  return (
    <div className="space-y-3">
      <p>
        共 {data.records.length} 笔 · 带星号的字段必填。日期与时间在同一列时只选成交时间。总费用请填各项合计。
      </p>
      <div className="grid grid-cols-2 gap-2 rounded-subtle bg-subtle p-3 sm:grid-cols-3 lg:grid-cols-5">
        {fields.map((field) => (
          <label key={field} className={css.field}>
            {columns[field][0]}
            {["code", "at", "side", "price", "quantity"].includes(field) ? " *" : ""}
            <PrecisionSelect<number | "">
              variant="field"
              value={mapping[field] ?? ""}
              onChange={(index) => assign({ ...mapping, [field]: index === "" ? undefined : Number(index) })}
              options={[
                ["", "不导入"],
                ...data.headers.map((label, i) => [i, `${i + 1} · ${label || "未命名"}`] as const),
              ]}
            />
          </label>
        ))}
      </div>
      <p className="text-ink2">
        {raw
          ? "识别内容仅供核对，请逐笔对照原文和截图，尤其是小数点和买卖方向。"
          : "可在下方直接修正，无需改原文件。"}
        只提交已选字段。成交编号用于核对当日重复记录，不保留原编号。
      </p>
      <div className={css.table}>
        <table className="whitespace-nowrap">
          <thead>
            <tr>
              <th>序号</th>
              {selected.map((k) => (
                <th key={k}>{columns[k][0]}</th>
              ))}
              {raw && <th>原文</th>}
            </tr>
          </thead>
          <tbody>
            {data.records.map((cells, i) => (
              <tr key={i}>
                <td className="font-mono-num">{i + 1}</td>
                {selected.map((k) => {
                  const col = mapping[k]!;
                  const value = cells[col] ?? "";
                  const required = !value && ["code", "at", "date", "side", "price", "quantity"].includes(k);
                  return (
                    <td key={k} className="!px-0.5 !py-1">
                      <input
                        aria-label={"第 " + (i + 1) + " 笔" + columns[k][0]}
                        value={value}
                        className={
                          "font-mono-num rounded-subtle bg-rail p-2 text-right text-ink1 outline-none focus:ring-1 focus:ring-optic " +
                          (required ? "ring-1 ring-gold " : "") +
                          (k === "at"
                            ? "w-44"
                            : k === "date" || k === "reason" || k === "reference"
                              ? "w-28"
                              : "w-24")
                        }
                        onChange={(e) => {
                          const records = data.records.slice();
                          records[i] = cells.slice();
                          while (records[i].length <= col) records[i].push("");
                          records[i][col] = e.target.value;
                          change({ ...data, records });
                        }}
                      />
                    </td>
                  );
                })}
                {raw && <td className="min-w-48 whitespace-normal break-words text-ink2">{raw[i]}</td>}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
