import { Suspense } from "react";
import { MarketPanoramaWorkspace } from "@/components/theme/MarketPanoramaWorkspace";
import { WorkspaceRouteSkeleton } from "@/components/shared/WorkspaceBootLoader";

export default function ThemeRoutePage() {
  return (
    <Suspense fallback={<WorkspaceRouteSkeleton variant="split" label="正在载入市场全景" />}>
      <MarketPanoramaWorkspace />
    </Suspense>
  );
}
