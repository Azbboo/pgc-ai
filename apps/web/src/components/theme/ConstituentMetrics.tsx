import { ArrowDown, ArrowUp, ArrowUpDown } from "lucide-react";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import type { SectorConstituentItem as Stock } from "@/lib/sectorResonanceApi";
import { signedFlow, stockMeasure, tone, type StockSortKey } from "./themeDiscovery";

export const MEASURES: [StockSortKey, string][] = [
  ["pct_chg", "当日涨跌"],
  ["ret_5d_pct", "5日涨幅"],
  ["amount_yi", "成交额"],
  ["mf_net_yi", "主力净流"],
  ["vol_ratio_5d", "5日量比"],
  ["boards", "连板"],
];

export function valueCell(s: Stock, key: StockSortKey) {
  const v = stockMeasure(s, key);
  if (v == null) return <span className="text-ink2">—</span>;
  if (key === "amount_yi") return fmtPrice(v, 1) + "亿";
  if (key === "vol_ratio_5d") return fmtPrice(v) + "倍";
  if (key === "boards") return v ? v + "板" : "—";
  return <span className={tone(v)}>{key === "mf_net_yi" ? signedFlow(v) : fmtPct(v)}</span>;
}

export function ConstituentSortHeaders({ sortBy, asc, onSort }: {
  sortBy: StockSortKey;
  asc: boolean;
  onSort: (key: StockSortKey, ascending: boolean) => void;
}) {
  return (
    <>
      {MEASURES.map(([key, name]) => {
        const SortIcon = key === sortBy ? (asc ? ArrowUp : ArrowDown) : ArrowUpDown;
        return (
          <th
            key={key}
            className="px-2 py-2 text-right font-medium"
            aria-sort={key === sortBy ? (asc ? "ascending" : "descending") : "none"}
          >
            <button
              type="button"
              onClick={() => {
                onSort(key, key === sortBy && !asc);
              }}
              className={`inline-flex items-center gap-0.5 hover:text-ink1 ${key === sortBy ? "text-optic" : ""}`}
            >
              {name}
              <SortIcon size={11} />
            </button>
          </th>
        );
      })}
    </>
  );
}
