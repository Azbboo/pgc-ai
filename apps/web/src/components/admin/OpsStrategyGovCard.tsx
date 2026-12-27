"use client";

import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { useCallback, useEffect, useRef, useState } from "react";
import { Filter, FlaskConical, RefreshCw, Search } from "lucide-react";
import { StrategyEvolutionLabSection } from "@/components/screener/StrategyEvolutionLabSection";
import { StrategyReviewDialog, type ReviewTarget } from "@/components/screener/StrategyReviewDialog";
import { CommandLog } from "./CommandLog";
import { adminApi } from "@/lib/adminApi";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { StrategyEvolutionPayload } from "@/types/screener";

export function OpsStrategyGovCard() {
  const toast = useTerminalStore((s) => s.pushToast);
  const [data, setData] = useState<StrategyEvolutionPayload>();
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [refresh, setRefresh] = useState(0);
  const [running, setRunning] = useState(false);
  const [days, setDays] = useState(45);
  const [review, setReview] = useState<ReviewTarget>();
  const [selected, setSelected] = useState("ALL");
  const [query, setQuery] = useState("");
  const [notice, setNotice] = useState("");
  const [remote, setRemote] = useState(false);
  const [polish, setPolish] = useState(false);
  const mountedRef = useRef(true);
  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);
  const load = useCallback(async () => {
    if (!mountedRef.current) return;
    setLoading(true);
    setError("");
    try {
      const next = await adminApi.getStrategyEvolution();
      if (!mountedRef.current) return;
      setData(next);
    } catch {
      if (!mountedRef.current) return;
      setError("策略记录暂不可用，请刷新重试");
    } finally {
      if (mountedRef.current) setLoading(false);
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  async function verify() {
    if (running) return;
    setRunning(true);
    try {
      const result = await adminApi.runStrategyEvolution({
        days,
        force_rescan: false,
        hydrate_remote: remote,
        polish_with_llm: polish,
      });
      if (!mountedRef.current) return;
      setData(result.evolution);
      setRefresh((n) => n + 1);
      setNotice(result.queued ? "" : result.outcome_note || "请核对验证结果。");
    } catch (e) {
      if (!mountedRef.current) return;
      toast({ title: "验证未完成", description: e instanceof Error ? e.message : undefined, tone: "warn" });
    } finally {
      if (mountedRef.current) setRunning(false);
    }
  }

  const all = data?.version_tree ?? [];
  const active = all.filter((v) => v.status === "ACTIVE");
  const pending = data?.proposals.filter((p) => p.status === "PROPOSED") ?? [];
  const list = active.filter((v) => v.strategy_name.includes(query.trim()));
  const busy = running || loading || !!review;
  return (
    <section className="space-y-4 text-xs">
      <div className="flex flex-wrap items-center gap-2.5">
        <label className="flex items-center gap-1.5 rounded-xl bg-panel px-3 text-ink2">
          <FlaskConical size={15} />
          <PrecisionSelect
            variant="compact"
            aria-label="验证区间"
            disabled={busy}
            value={days}
            onChange={(nextValue) => setDays(Number(nextValue))}
            options={[20, 45, 60].map((n) => [n, `近 ${n} 个交易日`] as const)}
          />
        </label>
        <label className="flex items-center gap-1.5 text-ink2">
          <input
            type="checkbox"
            checked={remote}
            disabled={busy}
            className="accent-optic"
            onChange={(e) => setRemote(e.target.checked)}
          />
          先更新行情
        </label>
        <label className="flex items-center gap-1.5 text-ink2" title="会使用平台模型预算，默认仅按规则验证">
          <input
            type="checkbox"
            checked={polish}
            disabled={busy}
            className="accent-optic"
            onChange={(e) => setPolish(e.target.checked)}
          />
          用模型复核归因
        </label>
        <button
          className="rounded-xl bg-optic px-4 py-2 font-semibold text-[var(--control-ink)] disabled:opacity-50"
          disabled={busy}
          onClick={verify}
        >
          {running ? "验证中…" : "验证策略"}
        </button>
        <button className="desk-button ml-auto" disabled={busy} onClick={load}>
          <RefreshCw size={14} className={loading ? "animate-spin" : ""} />
          刷新
        </button>
      </div>
      {notice && (
        <div className="rounded-xl bg-optic/10 p-3 text-optic" role="status">
          {notice}
        </div>
      )}
      <CommandLog strategy refresh={refresh} onSettled={() => { if (mountedRef.current) void load(); }} />
      {error && (
        <p role="alert" className="text-gold">
          {error}
        </p>
      )}
      {data && (
        <div className="grid min-w-0 items-start gap-4 xl:grid-cols-[232px_minmax(0,1fr)]">
          <div className="min-w-0 space-y-2 xl:sticky xl:top-0">
            <label className="flex items-center gap-2 rounded-xl bg-subtle px-3 py-0.5 text-ink2 focus-within:ring-1 focus-within:ring-optic">
              <Search size={14} />
              <input
                className="min-w-0 flex-1 bg-transparent outline-none"
                placeholder="搜索生效策略"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
            </label>
            <div className="flex max-h-[calc(100dvh-176px)] gap-1 overflow-auto xl:grid">
              <button
                className="inline-flex shrink-0 items-center gap-2 rounded-xl px-3 py-2.5 text-left aria-pressed:bg-panel aria-pressed:text-optic"
                aria-pressed={selected === "ALL"}
                onClick={() => setSelected("ALL")}
              >
                <Filter size={14} />
                全部策略 <span className="font-mono-num">{active.length}</span>
                <span className="ml-auto text-[11px] text-ink2">{pending.length} 待审</span>
              </button>
              {list.map((v) => {
                const pendingCount = pending.filter((p) => p.strategy_id === v.strategy_id).length;
                const watching = data.shadow_versions.filter((s) => s.strategy_id === v.strategy_id).length;
                return (
                  <button
                    key={v.version_id}
                    onClick={() => setSelected(v.strategy_id)}
                    aria-pressed={v.strategy_id === selected}
                    className="shrink-0 space-y-1 rounded-xl px-3 py-2 text-left text-ink1 hover:bg-panel/60 aria-pressed:bg-panel aria-pressed:text-optic"
                  >
                    <b className="font-medium">{v.strategy_name}</b>
                    <span className="flex items-center gap-2 text-[11px] text-ink2">
                      <span className="font-mono-num">{v.version_tag}</span>
                      {!!watching && <span className="text-purpleWarn">{watching} 跟测</span>}
                      {!!pendingCount && <span className="text-gold">{pendingCount} 待审</span>}
                    </span>
                  </button>
                );
              })}
              {!list.length && query && <div className="shrink-0 p-3 text-ink2">无匹配策略</div>}
            </div>
          </div>
          <div className="min-w-0 space-y-3">
            <div className="px-1 leading-6 text-ink2">
              {data.latest_trade_date ? (
                <>
                  <time>{data.latest_trade_date}</time> 行情 ·{" "}
                </>
              ) : (
                "未收到行情 · "
              )}
              {data.shadow_versions.length} 版跟测中。验证只生成建议，切换版本须先核对影响。
            </div>
            <StrategyEvolutionLabSection
              key={selected}
              evo={data}
              focusedStrategy={selected}
              isAdmin={!running}
              actingId={review?.ref ?? null}
              onClearFocus={() => setSelected("ALL")}
              onProposalAction={(ref, action) => setReview({ ref, action })}
              onRollback={(ref) => setReview({ ref, action: "rollback" })}
              onRetireShadow={(ref) => setReview({ ref, action: "retire" })}
            />
          </div>
        </div>
      )}
      {review && (
        <StrategyReviewDialog
          target={review}
          close={() => setReview(undefined)}
          onSaved={(res) => {
            setData(res.evolution);
            setRefresh((n) => n + 1);
            setNotice(res.message);
          }}
        />
      )}
    </section>
  );
}
