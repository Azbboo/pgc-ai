"use client";

import { WorkspaceRouteSkeleton } from "@/components/shared/WorkspaceBootLoader";
import dynamic from "next/dynamic";

const StockScreenerWorkspace = dynamic(
  () => import("@/components/screener/StockScreenerWorkspace").then((m) => m.StockScreenerWorkspace),
  {
    ssr: false,
    loading: () => <WorkspaceRouteSkeleton variant="split" label="正在载入选股矩阵" />,
  }
);

export default function ScreenerRoutePage() {
  return <StockScreenerWorkspace />;
}
