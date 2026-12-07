"use client";

import { Suspense } from "react";
import { AgentWarRoomWorkspace } from "@/components/agent/AgentWarRoomWorkspace";

export default function AgentWarRoomPage() {
  return (
    <Suspense
      fallback={
        <div className="flex h-full items-center justify-center bg-canvas text-xs text-ink2">
          正在载入情报作战室...
        </div>
      }
    >
      <AgentWarRoomWorkspace />
    </Suspense>
  );
}
