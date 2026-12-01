import { TerminalShell } from "@/components/layout/TerminalShell";

export default function TerminalGroupLayout({ children }: { children: React.ReactNode }) {
  return <TerminalShell>{children}</TerminalShell>;
}
