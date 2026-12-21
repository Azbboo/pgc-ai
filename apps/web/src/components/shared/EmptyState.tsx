import type { ReactElement } from "react";

interface EmptyStateProps {
  title: string;
  icon?: ReactElement;
  action?: ReactElement;
}

export function EmptyState({ title, icon, action }: EmptyStateProps) {
  return (
    <div className="flex min-w-0 flex-wrap items-center justify-center gap-2 p-3 text-xs text-ink2">
      {icon && <span aria-hidden>{icon}</span>}
      <span className="max-w-full truncate">{title}</span>
      {action}
    </div>
  );
}
