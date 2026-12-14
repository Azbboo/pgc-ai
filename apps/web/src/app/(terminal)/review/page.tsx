"use client";

import dynamic from "next/dynamic";

const DeductionWorkspace = dynamic(
  () => import("@/components/deduction/DeductionWorkspace").then((m) => m.DeductionWorkspace),
  {
    ssr: false,
    loading: () => (
      <div className="flex h-full min-h-[240px] items-center justify-center text-xs text-ink2">
        正在读取复盘…
      </div>
    ),
  }
);

export default function ReviewRoutePage() {
  return <DeductionWorkspace />;
}
