"use client";

import dynamic from "next/dynamic";

const DeductionWorkspace = dynamic(
  () => import("@/components/deduction/DeductionWorkspace").then((m) => m.DeductionWorkspace),
  {
    ssr: false,
    loading: () => (
      <div className="flex h-[calc(100vh-44px)] items-center justify-center text-xs text-ink2">
        正在载入盘后复盘推演室...
      </div>
    ),
  }
);

export default function ReviewRoutePage() {
  return <DeductionWorkspace />;
}
