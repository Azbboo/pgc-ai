"use client";

import Link from "next/link";
import { useState } from "react";
import { ChevronDown } from "lucide-react";
import { trackingHref, predatesDecision } from "@/components/research/notebookModel";
import { useTrackingAlerts } from "@/hooks/useTrackingAlerts";

export function TrackingUpdates({ close }: { close: () => void }) {
  const { query, mark, alerts } = useTrackingAlerts();
  const [expanded, setExpanded] = useState(false);
  if (query.isError)
    return (
      <button className="desk-button mb-2 text-gold" onClick={() => void query.refetch()}>
        研究更新暂时不可用，重试
      </button>
    );
  if (!alerts.length) return null;
  const visible = expanded ? alerts : alerts.slice(0, 3);
  return (
    <section className="mb-4 space-y-2 text-xs" aria-label="研究任务更新">
      <div className="flex items-center justify-between gap-2">
        <strong>
          研究更新 <span className="font-mono-num text-ink2">{query.data?.total}</span>
        </strong>
        <button
          disabled={mark.isPending}
          className="desk-button !text-optic"
          onClick={() => mark.mutate(visible)}
        >
          标记这 {visible.length} 条已读
        </button>
      </div>
      <div className="max-h-[43dvh] space-y-2 overflow-y-auto">
        {visible.map((note) => (
          <Link
            key={note.id}
            href={trackingHref(note)}
            onClick={() => {
              mark.mutate([note]);
              close();
            }}
            className="block space-y-1 rounded-subtle bg-subtle p-3 transition-colors hover:bg-optic/10"
          >
            <span className="flex items-center gap-2">
              {note.status === "due" && <span className="shrink-0 text-gold">到期</span>}
              <b className="min-w-0 flex-1 truncate">{note.title}</b>
              <time className="font-mono-num text-ink2">{note.as_of}</time>
            </span>
            <span className="block leading-5 text-ink2">
              {predatesDecision(note.updated_at, note.as_of) && (
                <span className="mr-1.5 text-gold">历史参照</span>
              )}
              {note.evidence}
            </span>
            <span className="block text-optic">查看跟踪与追问 ↗</span>
          </Link>
        ))}
      </div>
      {alerts.length > 3 && (
        <button
          className="desk-button w-full"
          aria-expanded={expanded}
          onClick={() => setExpanded(!expanded)}
        >
          {expanded
            ? "收起"
            : (query.data?.total ?? 0) > alerts.length
              ? "查看前 " + alerts.length + " 条"
              : "展开其余 " + (alerts.length - 3) + " 条"}
          <ChevronDown size={13} className={expanded ? "rotate-180" : ""} />
        </button>
      )}
      {expanded && (query.data?.total ?? 0) > alerts.length && (
        <p className="text-ink2">优先显示到期任务，标记已读后可继续查看。</p>
      )}
    </section>
  );
}
