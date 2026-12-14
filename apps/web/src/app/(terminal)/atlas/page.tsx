"use client";

import { WorkspaceRouteSkeleton } from "@/components/shared/WorkspaceBootLoader";
import dynamic from "next/dynamic";
import { Suspense } from "react";

function AtlasLoading() {
  return <WorkspaceRouteSkeleton variant="split" label="正在载入产业全景" />;
}

const AtlasWorkspace = dynamic(
  () => import("@/components/atlas/AtlasWorkspace").then((m) => m.AtlasWorkspace),
  {
    ssr: false,
    loading: AtlasLoading,
  }
);

export default function AtlasRoutePage() {
  return (
    <Suspense fallback={<AtlasLoading />}>
      <AtlasWorkspace />
    </Suspense>
  );
}
