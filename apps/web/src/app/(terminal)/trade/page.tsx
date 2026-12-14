import { WorkspaceRouteSkeleton } from "@/components/shared/WorkspaceBootLoader";
import { Suspense } from "react";
import { TradeWorkspace } from "@/components/trade/TradeWorkspace";

export default function TradePage() {
  return (
    <Suspense fallback={<WorkspaceRouteSkeleton variant="ledger" label="正在载入交易账本" />}>
      <TradeWorkspace />
    </Suspense>
  );
}
