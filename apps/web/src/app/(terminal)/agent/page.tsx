"use client";

import Link from "next/link";
import dynamic from "next/dynamic";
import { useSearchParams } from "next/navigation";
import { Suspense, useRef, useEffect } from "react";

const Briefing = dynamic(() =>
  import("@/components/agent/AgentWarRoomWorkspace").then((m) => m.AgentWarRoomWorkspace)
);
const PersonalSpace = dynamic(() =>
  import("@/components/research/library/PersonalSpace").then((m) => m.PersonalSpace)
);
const TaskDesk = dynamic(() => import("@/components/research/tasks/TaskDesk").then((m) => m.TaskDesk));
const links = [
  ["", "投研简报", "/agent"],
  ["study", "研究任务", "/agent?mode=study"],
  ["stock", "个股研究", "/research"],
  ["notes", "个人档案", "/research?tab=mine"],
  ["tasks", "跟踪任务", "/research?tab=tasks"],
  ["library", "资料库", "/agent?mode=library"],
  ["methods", "个人方法", "/agent?mode=methods"],
  ["memory", "记忆与纪律", "/agent?mode=memory"],
  ["circle", "圈内分享", "/research?tab=circle"],
] as const;

function Desk() {
  const section = useRef<HTMLAnchorElement>(null);
  const mode = useSearchParams().get("mode");
  const personal = mode === "library" || mode === "memory" || mode === "methods" ? mode : null;
  const current = personal ?? (mode === "study" ? "study" : "");
  useEffect(() => {
    const link = section.current,
      nav = link?.parentElement;
    if (link && nav && nav.scrollWidth > nav.clientWidth) {
      nav.scrollLeft = link.offsetLeft - Math.max(0, (nav.clientWidth - link.offsetWidth) / 2);
    }
  }, [current]);
  return (
    <div className="pgc-workspace-frame flex min-h-0 flex-col lg:h-full">
      <nav
        aria-label="投研工作区"
        className="relative flex shrink-0 gap-1 overflow-auto whitespace-nowrap rounded-xl bg-panel px-2 py-1"
      >
        {links.map(([k, label, path]) => (
          <Link
            key={k}
            href={path}
            prefetch={false}
            ref={current === k ? section : undefined}
            aria-current={current === k ? "page" : undefined}
            className={"desk-button !shrink-0 " + (current === k ? "bg-subtle !text-optic" : "")}
          >
            {label}
          </Link>
        ))}
      </nav>
      {personal ? (
        <PersonalSpace area={personal} />
      ) : mode === "study" ? (
        <TaskDesk />
      ) : (
        <div className="pgc-section-row min-h-0 flex-1">
          <Briefing />
        </div>
      )}
    </div>
  );
}
export default function AgentWarRoomPage() {
  return (
    <Suspense
      fallback={<div className="grid h-full place-items-center text-xs text-ink2">正在载入投研中心…</div>}
    >
      <Desk />
    </Suspense>
  );
}
