"use client";

import { useQuery } from "@tanstack/react-query";
import { BadgeHelp } from "lucide-react";
import { request } from "@/lib/httpClient";
import { useAuthStore } from "@/stores/useTerminalStore";
import { checkTime } from "@/components/research/notebookModel";
import type { Terms } from "./planModel";

export type Countercheck = {
  at: string;
  day: string | null;
  counter: string[];
  checks: string[];
  failures: string[];
  gaps: string[];
};

export function CountercheckView({ value: v }: { value: Countercheck }) {
  return (
    <section className="mt-3 space-y-2 rounded-xl bg-gold/[.07] p-3">
      <div className="flex flex-wrap items-center gap-2">
        <BadgeHelp size={15} className="text-gold" />
        <b>反方核验</b>
        <span className="text-ink2">
          收盘依据 <time className="font-mono-num">{v.day ?? "暂缺"}</time> · 规则核对
        </span>
      </div>
      {v.counter.map((t) => (
        <p key={t} className="break-words text-gold">
          {t}
        </p>
      ))}
      <details>
        <summary className="cursor-pointer text-optic">前提、同业与不利样本</summary>
        {[...v.checks, ...v.failures, ...v.gaps].map((t, i) => (
          <p key={i} className="mt-1.5 break-words">
            {t}
          </p>
        ))}
        <p className="mt-2 text-ink2">
          核验于 <time className="font-mono-num">{checkTime(v.at)}</time> · 未改动情景或防守价
        </p>
      </details>
    </section>
  );
}

export function Challenge({ terms }: { terms: Terms }) {
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const query = useQuery({
    queryKey: ["user", owner, "plan-check", terms],
    gcTime: 0,
    retry: 0,
    staleTime: 60_000,
    queryFn: ({ signal }) =>
      request<Countercheck>("/user/research/jobs/challenge", {
        signal,
        method: "POST",
        body: JSON.stringify(terms),
      }),
  });
  if (query.data) return <CountercheckView value={query.data} />;
  return (
    <p className="mt-3 text-ink2" role="status">
      {query.isLoading ? "正在核对原判断和反证…" : "暂时无法核对反证，保存时将再检查。个人判断仍需自行核实。"}
    </p>
  );
}
