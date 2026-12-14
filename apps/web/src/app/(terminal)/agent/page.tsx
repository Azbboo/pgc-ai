"use client";

import Link from "next/link";
import dynamic from "next/dynamic";
import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { ArrowLeft } from "lucide-react";
import { resolveCnAct } from "@/components/layout/flightDeckModel";

const Briefing = dynamic(() =>
  import("@/components/agent/AgentWarRoomWorkspace").then((m) => m.AgentWarRoomWorkspace)
);
const PersonalSpace = dynamic(() =>
  import("@/components/research/library/PersonalSpace").then((m) => m.PersonalSpace)
);
const TaskDesk = dynamic(() => import("@/components/research/tasks/TaskDesk").then((m) => m.TaskDesk));

function Desk() {
  const params = useSearchParams();
  const mode = params.get("mode");
  const personal = mode === "library" || mode === "memory" || mode === "methods" ? mode : null;
  const { specialistLabel } = resolveCnAct("agent", params.toString());
  return (
    <div className="pgc-workspace-frame flex min-h-0 flex-col lg:h-full">
      {specialistLabel && (
        <div className="flex h-8 shrink-0 items-center gap-1 border-b border-hairline bg-rail px-2 text-xs text-ink2">
          <Link href="/agent" className="inline-flex h-full items-center gap-1 hover:text-optic">
            <ArrowLeft size={14} />返回情报简报
          </Link>
          <span className="desk-separator" aria-hidden />
          <span>个人投研库 · {specialistLabel}</span>
        </div>
      )}
      {personal ? (
        <PersonalSpace area={personal} />
      ) : mode === "study" ? (
        <TaskDesk />
      ) : (
        <div className="min-h-0 flex-1">
          <Briefing />
        </div>
      )}
    </div>
  );
}
export default function AgentWarRoomPage() {
  return (
    <Suspense
      fallback={<div className="grid h-full place-items-center text-xs text-ink2">正在载入投研中心…</div>}
    >
      <Desk />
    </Suspense>
  );
}
