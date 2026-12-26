"use client";

import { AgentWarRoomWorkspace as Briefing } from "@/components/agent/AgentWarRoomWorkspace";
import Link from "next/link";
import dynamic from "next/dynamic";
import { useRouter, useSearchParams } from "next/navigation";
import { WorkspaceRouteSkeleton } from "@/components/shared/WorkspaceBootLoader";
import { legacyIntelHref } from "@/lib/legacyRoute";
import { useEffect } from "react";
import { ArrowLeft } from "lucide-react";
import { resolveCnAct } from "@/components/layout/flightDeckModel";

const PersonalSpace = dynamic(() =>
  import("@/components/research/library/PersonalSpace").then((m) => m.PersonalSpace)
);
const TaskDesk = dynamic(() => import("@/components/research/tasks/TaskDesk").then((m) => m.TaskDesk));

export default function AgentWarRoomPage() {
  const params = useSearchParams();
  const router = useRouter();
  const redirect = legacyIntelHref(params);
  useEffect(() => {
    if (redirect) router.replace(redirect, { scroll: false });
  }, [redirect, router]);
  if (redirect) return <WorkspaceRouteSkeleton variant="split" label="正在打开市场情报" />;
  const mode = params.get("mode");
  const personal = mode === "library" || mode === "memory" || mode === "methods" ? mode : null;
  const { specialistLabel } = resolveCnAct("agent", params.toString());
  return (
    <div className="pgc-workspace-frame flex min-h-0 flex-col lg:h-full">
      {specialistLabel && (
        <div className="flex h-8 shrink-0 items-center gap-1 border-b border-hairline bg-rail px-2 text-xs text-ink2">
          <Link href="/agent" className="inline-flex h-full items-center gap-1 hover:text-optic">
            <ArrowLeft size={14} />返回 AI 精选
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
