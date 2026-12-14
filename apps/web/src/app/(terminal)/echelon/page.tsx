"use client";

import { WorkspaceRouteSkeleton } from "@/components/shared/WorkspaceBootLoader";
import dynamic from "next/dynamic";

const EchelonWorkspace = dynamic(
  () => import("@/components/echelon/EchelonWorkspace").then((m) => m.EchelonWorkspace),
  {
    ssr: false,
    loading: () => <WorkspaceRouteSkeleton variant="ladder" label="正在载入连板梯队" />,
  }
);

export default function EchelonRoutePage() {
  return <EchelonWorkspace />;
}
