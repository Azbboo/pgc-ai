"use client";

import { Suspense, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { DatedResearch } from "@/components/research/DatedResearch";
import { StockResearch } from "@/components/research/StockResearch";
import { decisionSource, stockFromLink } from "@/lib/decisionSource";
import { useTerminalStore } from "@/stores/useTerminalStore";

function ResearchRoute() {
  const params = useSearchParams();
  const tab = params.get("tab");
  const initial = tab === "circle" || tab === "mine" || tab === "tasks" ? tab : "compose";
  const symbol = stockFromLink(params);
  const current = useTerminalStore((s) => s.activeSymbol);
  const [opened, setOpened] = useState("");
  useEffect(() => {
    if (symbol && symbol !== useTerminalStore.getState().activeSymbol) {
      useTerminalStore.getState().selectStock(symbol, false);
    }
    setOpened(symbol);
  }, [symbol, params]);
  if (symbol && opened !== symbol && symbol !== current) {
    return (
      <div role="status" className="p-4 text-xs text-ink2">
        正在切换研究对象…
      </div>
    );
  }
  if (params.has("cutoff")) {
    const day = params.get("cutoff") === "1" ? (params.get("day") ?? "") : "";
    return <DatedResearch key={symbol + day} day={day} symbol={symbol} {...decisionSource(params, symbol)} />;
  }
  return <StockResearch key={symbol} initial={initial} {...decisionSource(params, current)} />;
}

export default function ResearchPage() {
  return (
    <Suspense>
      <ResearchRoute />
    </Suspense>
  );
}
