"use client";

import Link from "next/link";
import { ArrowLeft, BookOpen } from "lucide-react";
import { useTerminalStore } from "@/stores/useTerminalStore";

export default function UsReviewStubPage() {
  const setActiveView = useTerminalStore((s) => s.setActiveView);
  return (
    <div className="flex h-[calc(100vh-44px)] flex-col items-center justify-center bg-app p-6 text-center text-xs">
      <BookOpen className="h-8 w-8 text-gold" />
      <h1 className="mt-2 text-sm font-bold text-ink1">美股盘后复盘与账本归因（二期预留）</h1>
      <p className="mt-1 max-w-md text-ink2">
        期权模拟持仓与交易复盘记录将于盈亏沙盘账本模块联动交付。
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
