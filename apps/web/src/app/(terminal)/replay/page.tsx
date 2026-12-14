import { WorkspaceRouteSkeleton } from "@/components/shared/WorkspaceBootLoader";
import { Suspense } from "react";
import { ReplayWorkspace } from "@/components/replay/ReplayWorkspace";
import "@/components/replay/replay.css";

export default function ReplayPage() {
  return (
    <Suspense fallback={<WorkspaceRouteSkeleton variant="split" label="正在载入强弱回放" />}>
      <ReplayWorkspace />
    </Suspense>
  );
}
