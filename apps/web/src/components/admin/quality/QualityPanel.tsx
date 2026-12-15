"use client";

import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { useState } from "react";
import { ArrowLeft, ChevronRight, Clock3, History, Pin, RefreshCw, Save } from "lucide-react";
import { useInspections } from "./useInspections";
import { Evidence } from "./Evidence";
import { labels, needsAttention, when, visible, type Scope } from "./model";
import css from "./quality.module.css";

export function QualityPanel() {
  const { report, history, run, setRun, request } = useInspections();
  const [scope, setScope] = useState<Scope>("all");
  const [selection, setSelection] = useState("");
  const [expanded, setExpanded] = useState(false);
  const checks = report.data?.checks ?? [];
  const cases = history.data?.cases ?? [];
  const total = checks.filter(needsAttention).length;
  const tracked = cases.filter((c) => c.state === "open");
  const current = visible(checks, scope, cases);
  const focus =
    current.find((c) => c.key === selection) ?? current.find((c) => c.state === "error") ?? current[0];
  const activeCase = cases.find((x) => x.check_key === focus?.key);
  const busy = request.isPending || report.isFetching;
  const filters: [Scope, string][] = [
    ["all", "全部"],
    ["issues", "待处理 " + total],
    ["tracked", "跟踪中 " + tracked.length],
    ["CN_A", "A 股"],
    ["US", "美股"],
  ];
  const read = (id: string) => {
    setSelection(focus?.key ?? "");
    setRun(id);
    setScope("all");
  };
  const show = () => {
    setScope("all");
    setExpanded(false);
  };
  return (
    <div className={css.panel}>
      <div className={css.toolbar}>
        <div className={css.filters} aria-label="筛选检查项目">
          {filters.map(([code, name]) => (
            <button
              key={code}
              aria-pressed={scope === code}
              onClick={() => {
                setScope(code);
                setExpanded(false);
              }}
            >
              {name}
            </button>
          ))}
        </div>
        <div className={css.buttons}>
          <label className={css.history}>
            <History size={14} />
            <PrecisionSelect
              variant="compact"
              aria-label="检查记录"
              disabled={busy}
              value={run}
              onChange={read}
              options={[
                ["", "当前检查"],
                ...(history.data?.runs ?? []).map((r) => {
                  const total = (r.counts.error ?? 0) + (r.counts.attention ?? 0) + (r.counts.unknown ?? 0);
                  return [r.run_id, `${when(r.captured_at)} · ${total} 项待处理`] as const;
                }),
                ...(run && !history.data?.runs.some((r) => r.run_id === run) ? [[run, "历史记录"] as const] : []),
              ]}
            />
          </label>
          {run ? (
            <button className="desk-button" onClick={() => read("")}>
              返回当前
            </button>
          ) : (
            <>
              <button
                className="desk-button"
                disabled={busy}
                title="重新读取当前数据"
                onClick={() => {
                  void report.refetch();
                  void history.refetch();
                }}
              >
                <RefreshCw size={14} className={report.isFetching ? "animate-spin" : ""} />
                刷新
              </button>
              <button
                className={css.primary}
                disabled={busy || !report.data}
                title="重新读取并保存本次检查"
                onClick={() => request.mutate({ kind: "capture" })}
              >
                <Save size={14} />
                保存报告
              </button>
            </>
          )}
        </div>
      </div>
      {history.isError && (
        <div role="alert" className="text-xs text-gold">
          检查记录读取失败
          <button className="desk-button ml-2" onClick={() => history.refetch()}>
            重试
          </button>
        </div>
      )}
      {report.isError ? (
        <div className={css.blank} role="alert">
          无法读取检查结果
          <button className="desk-button" onClick={() => report.refetch()}>
            重试
          </button>
        </div>
      ) : !report.data ? (
        <div className={css.blank} role="status">
          正在核对各市场的采集记录…
        </div>
      ) : (
        <div className={css.split} data-expanded={expanded && !!focus}>
          <section className={css.stream} aria-label="检查项目">
            <div className={css.asof}>
              <Clock3 size={14} />
              {run ? "留档" : "检查于"}
              <time>{when(report.data.captured_at)}</time> 上海时间
            </div>
            {current.map((c) => (
              <button
                key={c.key}
                className={css.row}
                data-state={c.state}
                aria-current={c === focus ? "true" : undefined}
                onClick={() => {
                  setSelection(c.key);
                  setExpanded(true);
                }}
              >
                <span className={css.dot} />
                <span className={css.subject}>
                  <span>
                    <b>{c.label}</b>
                    {c.market === "US" && <em>美股</em>}
                    {tracked.some((x) => x.check_key === c.key) && (
                      <Pin size={12} aria-label="跟踪中" className="text-optic" />
                    )}
                  </span>
                  <small>{c.summary}</small>
                </span>
                <span className={css.state}>{labels[c.state]}</span>
                <ChevronRight size={13} className="text-ink2" />
              </button>
            ))}
            {!focus && (
              <div className={css.blank}>
                {scope === "tracked" ? "尚无跟踪中的异常，选择一项待处理记录开始跟踪" : "此范围内暂无项目"}
                <button className="desk-button" onClick={show}>
                  查看全部
                </button>
              </div>
            )}
          </section>
          {focus && (
            <div className={css.pane}>
              <button className={css.back} onClick={() => setExpanded(false)}>
                <ArrowLeft size={14} />
                检查项目
              </button>
              <Evidence
                key={focus.key + run}
                check={focus}
                current={activeCase}
                historical={!!run}
                busy={busy || history.isError || history.isLoading}
                load={read}
                track={() => request.mutate({ kind: "track", key: focus.key })}
                review={(row) => {
                  setSelection(row.check_key);
                  setScope("all");
                  request.mutate({ kind: "review", row });
                }}
              />
            </div>
          )}
        </div>
      )}
    </div>
  );
}
