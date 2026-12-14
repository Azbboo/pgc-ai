import { PrivateWorkspaceGate } from "@/components/auth/PrivateWorkspaceGate";
import { TerminalShell } from "@/components/layout/TerminalShell";

export default function TerminalGroupLayout({ children }: { children: React.ReactNode }) {
  return <PrivateWorkspaceGate><TerminalShell>{children}</TerminalShell></PrivateWorkspaceGate>;
}
