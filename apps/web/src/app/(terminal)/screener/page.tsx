"use client";

import dynamic from "next/dynamic";

const StockScreenerWorkspace = dynamic(
  () => import("@/components/screener/StockScreenerWorkspace").then((m) => m.StockScreenerWorkspace),
  {
    ssr: false,
    loading: () => (
      <div className="flex h-full min-h-[240px] items-center justify-center text-xs text-ink2">
        正在载入选股入池工作台...
      </div>
    ),
  }
);

export default function ScreenerRoutePage() {
  return <StockScreenerWorkspace />;
}
