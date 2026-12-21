import type { ReactNode } from "react";

interface WorkspaceBarProps {
  left: ReactNode;
  right?: ReactNode;
  className?: string;
}

export function WorkspaceBar({ left, right, className = "" }: WorkspaceBarProps) {
  return (
    <header className={`pgc-workspace-bar ${className}`}>
      <div className="flex min-w-0 max-w-full flex-wrap items-center gap-2">{left}</div>
      {right && <div className="ml-auto flex min-w-0 max-w-full flex-wrap items-center gap-2">{right}</div>}
    </header>
  );
}
