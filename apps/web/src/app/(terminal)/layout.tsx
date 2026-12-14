import { Suspense } from "react";
import { PrivateWorkspaceGate } from "@/components/auth/PrivateWorkspaceGate";
import { TerminalShell } from "@/components/layout/TerminalShell";

export default function TerminalGroupLayout({ children }: { children: React.ReactNode }) {
  return (
    <Suspense fallback={<div role="status">正在打开工作台…</div>}>
      <PrivateWorkspaceGate>
        <TerminalShell>{children}</TerminalShell>
      </PrivateWorkspaceGate>
    </Suspense>
  );
}
