"use client";

import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import Link from "next/link";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { BookOpenText, ChevronRight } from "lucide-react";
import type { ApiPlanReportRef } from "@pgc-ai/api-contract";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { request } from "@/lib/httpClient";
import { labelFor, type Report } from "./planDraft";
import { planTime } from "./planModel";
import css from "./TradeDesk.module.css";

export function usePlanReports(symbol: string, ready: boolean, ref?: ApiPlanReportRef) {
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const token = useAuthStore((s) => s.accessToken);
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch);
  return useQuery({
    queryKey: ["user", owner, "plan-reports", symbol, ref?.key, ref?.revision],
    enabled: !!owner && !!token && !hidden && ready,
    queryFn: ({ signal }) =>
      request<Report[]>(
        "/user/plans/reports?symbol=" +
          encodeURIComponent(symbol) +
          (ref ? "&key=" + encodeURIComponent(ref.key) + "&revision=" + ref.revision : ""),
        { token, signal }
      ),
    staleTime: 0,
    retry: false,
  });
}

export function ReportText({ report: r }: { report: Report }) {
  return (
    <div className="space-y-1 break-words text-ink2">
      <p>
        <time className="font-mono-num">{planTime(r.delivered)}</time> 交付 · 行情日{" "}
        <time className="font-mono-num">{r.day ?? "暂缺"}</time>
      </p>
      <p className="text-ink1">{r.conclusion}</p>
      {r.caution && <p className="text-gold">反证　{r.caution}</p>}
      {r.gap && <p>缺口　{r.gap}</p>}
      <Link
        href={"/agent?mode=study&job=" + encodeURIComponent(r.key) + "&version=" + r.revision}
        target="_blank"
        rel="noopener noreferrer"
        className="inline-flex items-center gap-1 text-optic"
      >
        在新窗口查看报告 <ChevronRight size={13} />
      </Link>
    </div>
  );
}

export function ReportEvidence({ report }: { report: Report }) {
  return (
    <details className="mb-3 rounded-subtle bg-subtle p-2.5">
      <summary className="cursor-pointer break-words text-optic">
        {labelFor(report)} · 第 {report.revision} 版 · {report.question}
      </summary>
      <ReportText report={report} />
    </details>
  );
}

export function ReportPicker({ symbol, select }: { symbol: string; select: (report: Report) => void }) {
  const [open, setOpen] = useState(false);
  const [id, setId] = useState(0);
  const query = usePlanReports(symbol, open);
  const selected = query.data?.[id];
  return (
    <div className="mb-3">
      <button
        type="button"
        aria-expanded={open}
        className="inline-flex items-center gap-1.5 py-1 text-optic"
        onClick={() => setOpen(!open)}
      >
        <BookOpenText size={15} /> {open ? "收起研究建议" : "用研究报告更新草稿"}
      </button>
      {open && (
        <section className="mt-1 space-y-2 rounded-card bg-subtle p-3">
          {query.isError ? (
            <button className="text-gold" onClick={() => void query.refetch()}>
              读取失败，重试
            </button>
          ) : query.isPending ? (
            <p>查找同股研究…</p>
          ) : !selected ? (
            <p className="text-ink2">最近没有匹配的个股报告。可在投研任务中打开指定报告拟定预案。</p>
          ) : (
            <>
              <label className={css.field}>
                本人近期的个股报告
                <PrecisionSelect
                  variant="field"
                  value={id}
                  onChange={(nextValue) => setId(Number(nextValue))}
                  options={(query.data ?? []).map((r, i) => [
                    i, `${labelFor(r)} · 第 ${r.revision} 版 · ${r.question}`,
                  ] as const)}
                />
              </label>
              <ReportText report={selected} />
              <p className="text-ink2">按剩余字数和条数补入待核依据与条件。保留原价位、应对及已填内容。</p>
              <button className={css.secondary} onClick={() => select(selected)}>
                采用这版报告起草
              </button>
            </>
          )}
        </section>
      )}
    </div>
  );
}
