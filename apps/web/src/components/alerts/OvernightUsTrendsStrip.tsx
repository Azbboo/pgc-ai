"use client";

import Link from "next/link";
import { useState } from "react";
import type { ApiUSSectorTrend } from "@pgc-ai/api-contract";
import { MarketChange } from "@/components/shared/MarketChange";
import { marketLabel, subthemeHref } from "@/lib/crossMarketApi";
import { useTerminalStore } from "@/stores/useTerminalStore";

const strength = (row: ApiUSSectorTrend) => Math.abs(Number.isFinite(row.ret_1d) ? row.ret_1d! : row.ret_5d ?? 0);

export function overnightTrends(rows?: ApiUSSectorTrend[]) {
  return (rows ?? [])
    .filter((row) => Number.isFinite(row.ret_1d) || Number.isFinite(row.ret_5d))
    .sort((a, b) => Number(b.active === true) - Number(a.active === true) || strength(b) - strength(a));
}

export function OvernightUsTrendsStrip({ rows, day }: { rows: ApiUSSectorTrend[]; day?: string }) {
  const [expanded, setExpanded] = useState(false);
  const dates = [...new Set(rows.map((t) => t.us_trade_date))];
  return (
    <section aria-label="隔夜美股板块风向" className="space-y-1.5">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="font-semibold text-ink1">隔夜美股板块风向</h3>
        {dates.length === 1 && <time className="font-mono-num tabular-nums">{dates[0]}</time>}
        {rows.length > 6 && (
          <button type="button" className="desk-button ml-auto" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
            {expanded ? "收起" : "展开全部"}
          </button>
        )}
      </div>
      <div className="grid grid-cols-[repeat(auto-fit,minmax(min(100%,max(192px,48%)),1fr))] gap-1.5">
        {rows.slice(0, expanded ? rows.length : 6).map((t) => (
          <Link
            key={t.subtheme_code}
            className="min-w-0 rounded-card border border-hairline bg-subtle p-2 hover:border-optic"
            onClick={() => useTerminalStore.getState().closeNotificationDrawer()}
            href={subthemeHref(t.subtheme_code, day)}
          >
            <div className="flex items-center justify-between gap-1 text-ink1">
              <strong className="truncate font-medium">{marketLabel(t.subtheme_name, "细分赛道")}</strong>
              <span className="font-mono-num tabular-nums">{t.symbol}</span>
            </div>
            {dates.length > 1 && <time className="font-mono-num tabular-nums">{t.us_trade_date}</time>}
            <div className="flex flex-wrap justify-between gap-x-1 font-mono-num tabular-nums">
              <span>单日 <MarketChange value={t.ret_1d} /></span>
              <span>5日 <MarketChange value={t.ret_5d} /></span>
            </div>
            <div className="flex flex-wrap justify-between gap-x-1 font-mono-num text-[11px] tabular-nums">
              {t.leaders.slice(0, 2).map((l) => <span key={l.symbol}>{l.symbol} <MarketChange value={l.ret_1d} /></span>)}
            </div>
          </Link>
        ))}
      </div>
    </section>
  );
}
