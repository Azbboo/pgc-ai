"use client";

import { WorkspaceRouteSkeleton } from "@/components/shared/WorkspaceBootLoader";
import dynamic from "next/dynamic";

const DeductionWorkspace = dynamic(
  () => import("@/components/deduction/DeductionWorkspace").then((m) => m.DeductionWorkspace),
  {
    ssr: false,
    loading: () => <WorkspaceRouteSkeleton variant="ledger" label="正在载入盘后复盘" />,
  }
);

export default function ReviewRoutePage() {
  return <DeductionWorkspace />;
}
