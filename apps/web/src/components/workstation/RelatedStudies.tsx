"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { useAdvisorThreads } from "@/stores/advisorThreads";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { get } from "@/components/research/library/client";
import { status, type Job } from "@/components/research/tasks/model";

type Shortcut = Pick<Job, "key" | "status" | "finished"> & { question: string; symbols: string[] };

export function RelatedStudies({ symbol }: { symbol: string }) {
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const hidden = useTerminalStore((s) => s.hideSymbols || s.hideResearch || s.privacyMode);
  const thread = useAdvisorThreads((s) => s.items[symbol]);
  const query = useQuery({
    queryKey: ["user", owner, "jobs", "recent"],
    enabled: !!owner && !hidden,
    queryFn: ({ signal }) => get<Shortcut[]>("/jobs/recent", signal),
    gcTime: 0,
    staleTime: 30_000,
    retry: false,
    refetchInterval: (q) =>
      q.state.data?.some((x) => x.status === "queued" || x.status === "running") ? 60_000 : false,
  });
  const recent = query.data?.find((r) => r.symbols.includes(symbol));
  if (hidden || !owner || (!recent && !thread?.turns.length && !thread?.draft)) return null;
  return (
    <div className="mx-3 mb-1 flex min-w-0 shrink-0 items-center gap-1 rounded-lg bg-subtle px-2 py-1.5 text-[11px]">
      {recent && (
        <Link
          className="flex min-w-0 flex-1 items-center gap-1"
          title={recent.question}
          href={"/agent?mode=study&job=" + recent.key}
          prefetch={false}
        >
          <span className="shrink-0 text-optic">研究{status[recent.status]}</span>
          <span className="truncate">{recent.question}</span>
        </Link>
      )}
      {(!!thread?.turns.length || !!thread?.draft) && (
        <Link
          href={"/agent?mode=advisor&symbol=" + symbol}
          prefetch={false}
          className="ml-auto shrink-0 text-optic"
        >
          继续对话 ↗
        </Link>
      )}
    </div>
  );
}
