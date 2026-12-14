"use client";
import { useEffect, useState } from "react";
import { useScrollPlace } from "@/hooks/useScrollPlace";
import { useSheetField } from "@/hooks/useSheetField";
import { kolApi } from "@/lib/kolApi";
import type { KolBatchBadgeItem } from "@/types/terminal";

export function useCandidatePage<T extends { symbol: string }>(
  items: T[],
  listKey: string,
  narrow: boolean,
  radar: boolean,
  showBadges: boolean,
  accessToken: string | null
) {
  const [page, setPage] = useSheetField("screen-page", { key: "", index: 0 });
  const { element: resultsRef } = useScrollPlace(radar ? "screener/" + listKey : "");
  const pageSize = narrow ? 10 : 25;
  const pageCount = Math.ceil(items.length / pageSize);
  const current = page.key === listKey ? Math.max(0, Math.min(page.index, pageCount - 1)) : 0;
  const slice = items.slice(current * pageSize, (current + 1) * pageSize);
  const paging = pageCount > 1 && (
    <nav
      aria-label="候选分页"
      className="flex flex-wrap items-center justify-between gap-1 rounded-[var(--subtle-radius)] bg-subtle px-2 py-1 text-[11px] text-ink2"
    >
      <span className="font-mono-num tabular-nums">
        {current * pageSize + 1}–{current * pageSize + slice.length} / {items.length} 只
      </span>
      <div className="flex items-center gap-1">
        <button type="button" className="desk-button" disabled={!current} onClick={() => goPage(current - 1)}>
          上一页
        </button>
        <select
          aria-label="候选页码"
          className="font-mono-num tabular-nums rounded-md bg-panel px-2 py-1"
          value={current}
          onChange={(e) => goPage(Number(e.target.value))}
        >
          {Array.from({ length: pageCount }, (_, i) => (
            <option value={i} key={i}>
              {i + 1} / {pageCount}
            </option>
          ))}
        </select>
        <button type="button" className="desk-button" disabled={current + 1 >= pageCount} onClick={() => goPage(current + 1)}>
          下一页
        </button>
      </div>
    </nav>
  );
  function goPage(index: number) {
    setPage({ key: listKey, index });
    window.requestAnimationFrame(() => document.getElementById("screener-rows")?.scrollIntoView({ block: "start" }));
  }

  const [kolBadges, setKolBadges] = useState<Record<string, KolBatchBadgeItem>>({});
  const itemSymbolsKey = !showBadges ? "" : slice.map((x) => x.symbol).join(",");

  useEffect(() => {
    if (!itemSymbolsKey) {
      setKolBadges({});
      return;
    }
    let cancelled = false;
    kolApi
      .batchStockBadges(itemSymbolsKey.split(","), 7, accessToken)
      .then((res) => {
        if (!cancelled) setKolBadges(res.badges || {});
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [itemSymbolsKey, accessToken]);

  return { slice, paging, resultsRef, kolBadges };
}
