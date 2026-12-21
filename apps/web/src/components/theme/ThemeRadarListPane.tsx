"use client";

import { Search } from "lucide-react";
import { fmtPct } from "@/lib/formatters";
import type { ThemeRadarItem } from "@/types/terminal";

export type ThemeSortKey = "strength" | "pct_chg" | "chg_speed" | "main_net";

const SORT_OPTIONS: Array<{ id: ThemeSortKey; label: string }> = [
  { id: "strength", label: "强度" },
  { id: "pct_chg", label: "涨幅" },
  { id: "chg_speed", label: "5分涨速" },
  { id: "main_net", label: "主力净额" },
];

interface ThemeRadarListPaneProps {
  themes: ThemeRadarItem[];
  selectedSym: string;
  searchQ: string;
  sortBy: ThemeSortKey;
  onSearchChange: (q: string) => void;
  onSortChange: (k: ThemeSortKey) => void;
  onSelectTheme: (sym: string) => void;
}

export function ThemeRadarListPane({
  themes,
  selectedSym,
  searchQ,
  sortBy,
  onSearchChange,
  onSortChange,
  onSelectTheme,
}: ThemeRadarListPaneProps) {
  const maxStrength = Math.max(1, ...(themes.map((t) => t.strength ?? 0)));

  return (
    <aside className="flex w-full shrink-0 flex-col border-b border-hairline bg-rail lg:w-[295px] lg:border-b-0 lg:border-r">
      <div className="space-y-2 border-b border-hairline p-2.5">
        <div className="relative">
          <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-ink2" />
          <input
            value={searchQ}
            onChange={(e) => onSearchChange(e.target.value)}
            placeholder="筛选题材名称..."
            className="h-7 w-full rounded-subtle border border-hairline bg-panel pl-8 pr-2 text-xs text-ink1 outline-none focus:border-optic"
          />
        </div>
        <div className="grid grid-cols-4 gap-1 rounded-subtle bg-subtle p-0.5 text-[11px]">
          {SORT_OPTIONS.map((opt) => (
            <button
              key={opt.id}
              type="button"
              onClick={() => onSortChange(opt.id)}
              className={`rounded-subtle py-1 font-medium transition-colors ${
                sortBy === opt.id ? "bg-panel font-semibold text-ink1" : "text-ink2 hover:text-ink1"
              }`}
            >
              {opt.label}
            </button>
          ))}
        </div>
      </div>

      <div className="max-h-72 flex-1 divide-y divide-hairline overflow-y-auto lg:max-h-none">
        {themes.map((t, idx) => {
          const active = t.theme_symbol === selectedSym;
          const barPct = Math.min(100, Math.round(((t.strength ?? 0) / maxStrength) * 100));
          return (
            <button
              key={t.theme_symbol}
              type="button"
              onClick={() => onSelectTheme(t.theme_symbol)}
              className={`flex w-full flex-col gap-1 px-3 py-2 text-left transition-colors ${
                active ? "border-l-2 border-l-optic bg-optic/10" : "hover:bg-subtle/70"
              }`}
            >
              <div className="flex items-center justify-between gap-2">
                <div className="flex min-w-0 items-center gap-1.5">
                  <span
                    className={`font-mono-num flex h-4 w-4 shrink-0 items-center justify-center rounded-subtle text-[10px] font-bold ${
                      idx < 3 ? "bg-up/20 text-up" : "bg-subtle text-ink2"
                    }`}
                  >
                    {idx + 1}
                  </span>
                  <span className="truncate text-xs font-semibold text-ink1">{t.theme_name}</span>
                </div>
                <span className={`font-mono-num shrink-0 text-xs font-bold ${t.pct_chg == null ? "text-ink2" : t.pct_chg >= 0 ? "text-up" : "text-down"}`}>
                  {fmtPct(t.pct_chg)}
                </span>
              </div>

              <div className="font-mono-num flex items-center justify-between text-[10px] text-ink2">
                <div className="flex items-center gap-1.5">
                  {(t.zt_count ?? 0) > 0 && (
                    <span className="rounded-subtle bg-up/15 px-1 text-up">{t.zt_count}涨停</span>
                  )}
                  <span>
                    净流 {t.main_net_yi == null ? "—" : (t.main_net_yi > 0 ? "+" : "") + t.main_net_yi.toFixed(1) + "亿"}
                  </span>
                </div>
                <span>
                  涨速 {fmtPct(t.chg_speed)}
                </span>
              </div>

              <div className="h-1 w-full overflow-hidden rounded-full bg-subtle">
                <div
                  className={`h-full rounded-full ${t.pct_chg == null ? "bg-subtle" : t.pct_chg >= 0 ? "bg-up/75" : "bg-down/75"}`}
                  style={{ width: `${barPct}%` }}
                />
              </div>
            </button>
          );
        })}
      </div>
    </aside>
  );
}
