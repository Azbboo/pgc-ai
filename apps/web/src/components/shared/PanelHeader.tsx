import type { ReactNode } from "react";
import { InfoTip } from "./InfoTip";

interface PanelHeaderProps {
  title: string;
  count?: number;
  badge?: ReactNode;
  info?: string;
  actions?: ReactNode;
}

export function PanelHeader({ title, count, badge, info, actions }: PanelHeaderProps) {
  return (
    <header className="pgc-panel-head">
      <h3 className="text-[13px] font-semibold text-ink1">{title}</h3>
      {Number.isFinite(count) && <span className="font-mono-num text-xs text-ink2">{count}</span>}
      {badge}
      {info && <InfoTip label={title + "说明"} content={info} />}
      {actions && <div className="ml-auto flex min-w-0 max-w-full flex-wrap items-center gap-2">{actions}</div>}
    </header>
  );
}
