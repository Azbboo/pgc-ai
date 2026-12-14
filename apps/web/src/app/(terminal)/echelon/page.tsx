"use client";

import { MarketSubnav } from "@/components/theme/MarketSubnav";
import dynamic from "next/dynamic";

const EchelonWorkspace = dynamic(
  () => import("@/components/echelon/EchelonWorkspace").then((m) => m.EchelonWorkspace),
  {
    ssr: false,
    loading: () => (
      <div className="flex h-full min-h-[240px] items-center justify-center text-xs text-ink2">
        正在载入连板梯队视图...
      </div>
    ),
  }
);

export default function EchelonRoutePage() {
  return (
    <div className="pgc-workspace-frame flex h-full min-h-0 flex-col">
      <MarketSubnav />
      <div className="min-h-0 flex-1">
        <EchelonWorkspace />
      </div>
    </div>
  );
}
