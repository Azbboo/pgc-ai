"use client";

import { MarketSubnav } from "@/components/theme/MarketSubnav";
import dynamic from "next/dynamic";
import { Suspense } from "react";

const AtlasWorkspace = dynamic(
  () => import("@/components/atlas/AtlasWorkspace").then((m) => m.AtlasWorkspace),
  {
    ssr: false,
    loading: () => (
      <div className="flex h-full min-h-[280px] items-center justify-center text-xs text-ink2">
        正在载入产业全景写实拆解与宏观图谱大屏...
      </div>
    ),
  }
);

export default function AtlasRoutePage() {
  return (
    <div className="pgc-workspace-frame flex h-full min-h-0 flex-col">
      <MarketSubnav />
      <div className="min-h-0 flex-1">
        <Suspense
      fallback={
        <div className="flex h-full min-h-[280px] items-center justify-center text-xs text-ink2">
          正在载入产业全景大屏...
        </div>
      }
    >
      <AtlasWorkspace />
    </Suspense>
      </div>
    </div>
  );
}
