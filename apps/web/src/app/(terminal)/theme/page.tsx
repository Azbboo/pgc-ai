"use client";

import { WorkspaceRouteSkeleton } from "@/components/shared/WorkspaceBootLoader";
import dynamic from "next/dynamic";

const ThemeRadarWorkstation = dynamic(
  () => import("@/components/theme/ThemeRadarWorkstation").then((m) => m.ThemeRadarWorkstation),
  {
    ssr: false,
    loading: () => <WorkspaceRouteSkeleton variant="split" label="正在载入主线雷达" />,
  }
);

export default function ThemeRoutePage() {
  return <ThemeRadarWorkstation />;
}
