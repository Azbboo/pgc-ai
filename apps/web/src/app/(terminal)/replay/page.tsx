import { Suspense } from "react";
import { ReplayWorkspace } from "@/components/replay/ReplayWorkspace";
import "@/components/replay/replay.css";

export default function ReplayPage() {
  return (
    <Suspense fallback={<div role="status">正在打开强弱回放…</div>}>
      <ReplayWorkspace />
    </Suspense>
  );
}
