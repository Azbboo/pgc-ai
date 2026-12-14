import { Suspense } from "react";
import { TradeWorkspace } from "@/components/trade/TradeWorkspace";

export default function TradePage() {
  return (
    <Suspense fallback={<div className="m-auto text-xs text-ink2">正在打开我的交易…</div>}>
      <TradeWorkspace />
    </Suspense>
  );
}
