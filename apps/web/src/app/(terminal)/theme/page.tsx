"use client";

import dynamic from "next/dynamic";

const ThemeRadarWorkstation = dynamic(
  () => import("@/components/theme/ThemeRadarWorkstation").then((m) => m.ThemeRadarWorkstation),
  {
    ssr: false,
    loading: () => (
      <div className="flex h-full min-h-[240px] items-center justify-center text-xs text-ink2">
        正在载入题材异动雷达...
      </div>
    ),
  }
);

export default function ThemeRoutePage() {
  return <ThemeRadarWorkstation />;
}
