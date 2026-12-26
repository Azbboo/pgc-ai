import { Suspense } from "react";
import { redirect } from "next/navigation";
import { AgentWarRoomWorkspace } from "@/components/agent/AgentWarRoomWorkspace";
import { WorkspaceRouteSkeleton } from "@/components/shared/WorkspaceBootLoader";
import { legacyAgentRedirectUrl, type PageQuery } from "@/lib/legacyRoute";

export default async function AgentWarRoomPage({ searchParams }: { searchParams: Promise<PageQuery> }) {
  const target = legacyAgentRedirectUrl(await searchParams);
  if (target) redirect(target);
  return (
    <Suspense fallback={<WorkspaceRouteSkeleton variant="split" label="正在载入 AI 情报室" />}>
      <AgentWarRoomWorkspace />
    </Suspense>
  );
}
