"use client";

import dynamic from "next/dynamic";

const EchelonWorkspace = dynamic(
  () => import("@/components/echelon/EchelonWorkspace").then((m) => m.EchelonWorkspace),
  {
    ssr: false,
    loading: () => (
      <div className="flex h-[calc(100vh-44px)] items-center justify-center text-xs text-ink2">
        正在载入连板梯队视图...
      </div>
    ),
  }
);

export default function EchelonRoutePage() {
  return <EchelonWorkspace />;
}
