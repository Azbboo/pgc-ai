"use client";

import { Suspense } from "react";
import { UsFlowRadarView } from "@/components/us/UsFlowRadarView";

export default function UsFlowPage() {
  return (
    <Suspense fallback={<div role="status">正在打开期权异动…</div>}>
      <UsFlowRadarView />
    </Suspense>
  );
}
