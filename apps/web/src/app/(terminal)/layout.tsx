import { TerminalBootScreen, WorkspaceRouteSkeleton } from "@/components/shared/WorkspaceBootLoader";
import { Suspense } from "react";
import { PrivateWorkspaceGate } from "@/components/auth/PrivateWorkspaceGate";
import { TerminalShell } from "@/components/layout/TerminalShell";

export default function TerminalGroupLayout({ children }: { children: React.ReactNode }) {
  return (
    <Suspense fallback={<TerminalBootScreen label="正在校准交易台" />}>
      <PrivateWorkspaceGate>
        <TerminalShell>
          {/* Keep the same boundary across route transitions so an already visible desk stays on screen. */}
          <Suspense fallback={<WorkspaceRouteSkeleton variant="split" label="正在切换工作区" />}>
            {children}
          </Suspense>
        </TerminalShell>
      </PrivateWorkspaceGate>
    </Suspense>
  );
}
