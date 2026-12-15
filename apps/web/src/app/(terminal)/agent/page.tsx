"use client";

import { AgentWarRoomWorkspace as Briefing } from "@/components/agent/AgentWarRoomWorkspace";
import Link from "next/link";
import dynamic from "next/dynamic";
import { useRouter, useSearchParams } from "next/navigation";
import { WorkspaceRouteSkeleton } from "@/components/shared/WorkspaceBootLoader";
import { legacyIntelHref } from "@/lib/legacyRoute";
import { Fragment, useEffect, useRef } from "react";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { ArrowLeft } from "lucide-react";
import { resolveCnAct } from "@/components/layout/flightDeckModel";

const PersonalSpace = dynamic(() =>
  import("@/components/research/library/PersonalSpace").then((m) => m.PersonalSpace)
);
const TaskDesk = dynamic(() => import("@/components/research/tasks/TaskDesk").then((m) => m.TaskDesk));

const links = [
  ["", "返回 AI 精选", "/agent"],
  ["study", "研究任务", "/agent?mode=study"],
  ["stock", "个股研究", "/research"],
  ["notes", "个人档案", "/research?tab=mine"],
  ["tasks", "跟踪任务", "/research?tab=tasks"],
  ["library", "资料库", "/agent?mode=library"],
  ["methods", "个人方法", "/agent?mode=methods"],
  ["memory", "记忆与纪律", "/agent?mode=memory"],
  ["circle", "圈内分享", "/research?tab=circle"],
] as const;

function ClassicResearchNav({ current }: { current: string }) {
  const section = useRef<HTMLAnchorElement>(null);
  useEffect(() => {
    const link = section.current,
      nav = link?.parentElement;
    if (link && nav && nav.scrollWidth > nav.clientWidth) {
      nav.scrollLeft = link.offsetLeft - Math.max(0, (nav.clientWidth - link.offsetWidth) / 2);
    }
  }, [current]);
  return (
    <nav
      aria-label="投研工作区"
      className="relative flex h-[34px] shrink-0 items-center gap-0.5 overflow-x-auto whitespace-nowrap rounded-[var(--desk-round)] border border-hairline bg-rail px-2 [scrollbar-width:none]"
    >
      {links.map(([k, label, path]) => (
        <Fragment key={k}>
          {k === "notes" && <span className="desk-separator" aria-hidden="true" />}
          <Link
            href={path}
            prefetch={false}
            ref={current === k ? section : undefined}
            aria-current={current === k ? "page" : undefined}
            className={`relative inline-flex h-full shrink-0 items-center px-2.5 text-xs ${
              current === k
                ? "font-semibold text-ink1 after:absolute after:inset-x-2 after:bottom-0 after:h-0.5 after:rounded-t-sm after:bg-optic"
                : "text-ink2 hover:bg-ink2/5 hover:text-ink1"
            }`}
          >
            {label}
          </Link>
        </Fragment>
      ))}
    </nav>
  );
}

export default function AgentWarRoomPage() {
  const navMode = useTerminalStore((s) => s.navMode);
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
      {navMode === "classic" && specialistLabel ? (
        <ClassicResearchNav current={personal ?? (mode === "study" ? "study" : "")} />
      ) : specialistLabel && (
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
