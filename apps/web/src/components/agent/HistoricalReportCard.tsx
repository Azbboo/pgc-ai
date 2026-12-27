"use client";

import { useQuery } from "@tanstack/react-query";
import { ScrollText, X } from "lucide-react";
import type { components } from "@pgc-ai/api-contract";
import { ApiError, request } from "@/lib/httpClient";
import { useAuthStore } from "@/stores/useTerminalStore";

type ResearchReport = components["schemas"]["ResearchReport"];

interface HistoricalReportCardProps {
  jobId: string;
  revision?: string | null;
  onClose: () => void;
}

export function HistoricalReportCard({ jobId, revision, onClose }: HistoricalReportCardProps) {
  const token = useAuthStore((s) => s.accessToken);
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const cleanRev = revision?.trim() || "";

  const query = useQuery({
    queryKey: ["agent-historical-report", owner, jobId, cleanRev],
    enabled: Boolean(owner && token && jobId),
    retry: false,
    refetchOnWindowFocus: false,
    queryFn: ({ signal }) => {
      const qs = cleanRev ? "?revision=" + encodeURIComponent(cleanRev) : "";
      return request<ResearchReport>(
        "/user/research/jobs/" + encodeURIComponent(jobId) + "/reports" + qs,
        { token, signal }
      );
    },
  });

  const report = query.data;
  const notFound = query.error instanceof ApiError && query.error.status === 404;

  return (
    <section
      aria-label="关联历史原报告"
      data-report-job={jobId}
      data-report-revision={cleanRev || undefined}
      className="mx-3 mt-3 rounded-card border border-optic/35 bg-panel p-4 text-xs shadow-sm"
    >
      <header className="mb-3 flex flex-wrap items-center justify-between gap-2 border-b border-hairline pb-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <ScrollText size={15} className="text-optic" />
          <h3 className="font-semibold text-ink1">关联历史原报告</h3>
          <span className="font-mono-num rounded-subtle bg-subtle px-1.5 py-0.5 text-[11px] text-ink2">
            {jobId}
          </span>
          {(report?.revision ?? cleanRev) && (
            <span className="font-mono-num rounded-subtle bg-optic/15 px-1.5 py-0.5 text-[11px] font-medium text-optic">
              第 {report?.revision ?? cleanRev} 版
            </span>
          )}
          {report?.recorded_at && (
            <time className="font-mono-num text-[11px] text-ink2">{report.recorded_at.slice(0, 16)}</time>
          )}
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label="关闭历史原报告"
          className="inline-flex h-7 w-7 items-center justify-center rounded-subtle text-ink2 hover:bg-subtle hover:text-ink1"
        >
          <X size={15} />
        </button>
      </header>

      {!token || !owner ? (
        <p className="text-ink2">登录后可查看关联的历史原报告内容。</p>
      ) : query.isPending ? (
        <p role="status" className="text-ink2">
          正在读取历史原报告…
        </p>
      ) : query.isError ? (
        <div className="flex flex-wrap items-center gap-2 text-gold">
          <span>{notFound ? "未找到该版本的历史原报告记录。" : "历史原报告暂时无法读取，请稍后重试。"}</span>
          {!notFound && (
            <button type="button" className="desk-button" onClick={() => void query.refetch()}>
              重试
            </button>
          )}
        </div>
      ) : report ? (
        <div className="space-y-2.5 leading-relaxed">
          {report.scope?.question && (
            <p className="font-medium text-ink1">研究问题：{report.scope.question}</p>
          )}
          {report.digest && <p className="whitespace-pre-wrap text-ink1">{report.digest}</p>}
          {report.analysis?.summary && report.analysis.summary !== report.digest && (
            <p className="whitespace-pre-wrap text-ink2">{report.analysis.summary}</p>
          )}
          {report.analysis?.counter && (
            <p className="rounded-subtle bg-gold/10 px-2.5 py-1.5 text-gold">
              反证与风险：{report.analysis.counter}
            </p>
          )}
          {!!report.analysis?.gaps?.length && (
            <ul className="list-disc space-y-0.5 pl-4 text-ink2">
              {report.analysis.gaps.map((gap, i) => (
                <li key={i}>{gap}</li>
              ))}
            </ul>
          )}
        </div>
      ) : null}
    </section>
  );
}
