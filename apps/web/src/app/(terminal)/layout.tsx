import { TerminalBootScreen } from "@/components/shared/WorkspaceBootLoader";
import { Suspense } from "react";
import { PrivateWorkspaceGate } from "@/components/auth/PrivateWorkspaceGate";
import { TerminalShell } from "@/components/layout/TerminalShell";

export default function TerminalGroupLayout({ children }: { children: React.ReactNode }) {
  return (
    <Suspense fallback={<TerminalBootScreen label="正在校准交易台" />}>
      <PrivateWorkspaceGate>
        <TerminalShell>{children}</TerminalShell>
      </PrivateWorkspaceGate>
    </Suspense>
  );
}
