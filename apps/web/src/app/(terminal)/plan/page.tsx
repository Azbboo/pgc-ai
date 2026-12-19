import { Suspense } from "react";
import { WorkspaceRouteSkeleton } from "@/components/shared/WorkspaceBootLoader";
import { TodayPlanWorkspace } from "@/components/plan/TodayPlanWorkspace";

export default function PlanPage() {
  return (
    <Suspense fallback={<WorkspaceRouteSkeleton variant="ledger" label="正在载入今日预案" />}>
      <TodayPlanWorkspace />
    </Suspense>
  );
}
