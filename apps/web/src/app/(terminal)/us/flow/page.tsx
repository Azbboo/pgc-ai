"use client";

import { WorkspaceRouteSkeleton } from "@/components/shared/WorkspaceBootLoader";
import { Suspense } from "react";
import { UsFlowRadarView } from "@/components/us/UsFlowRadarView";

export default function UsFlowPage() {
  return (
    <Suspense fallback={<WorkspaceRouteSkeleton variant="options" label="正在载入期权异动" />}>
      <UsFlowRadarView />
    </Suspense>
  );
}
