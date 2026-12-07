"use client";

import Link from "next/link";
import { ArrowLeft, TrendingUp } from "lucide-react";
import { useTerminalStore } from "@/stores/useTerminalStore";

export default function UsStocksStubPage() {
  const setActiveView = useTerminalStore((s) => s.setActiveView);
  return (
    <div className="flex h-[calc(100vh-44px)] flex-col items-center justify-center bg-app p-6 text-center text-xs">
      <TrendingUp className="h-8 w-8 text-optic" />
      <h1 className="mt-2 text-sm font-bold text-ink1">美股全市场正股看盘（二期预留）</h1>
      <p className="mt-1 max-w-md text-ink2">
        一期已就绪核心精锐池期权与正股联动看盘，全市场美股正股深度筛选将于二期开放。
      </p>
      <Link
        href="/us/options"
        onClick={() => setActiveView("us_options")}
        className="mt-4 inline-flex items-center gap-1 rounded-md border border-hairline bg-panel px-3 py-1.5 text-ink1 hover:border-optic"
      >
        <ArrowLeft className="h-3.5 w-3.5" />
        前往美股期权工作台
      </Link>
    </div>
  );
}
