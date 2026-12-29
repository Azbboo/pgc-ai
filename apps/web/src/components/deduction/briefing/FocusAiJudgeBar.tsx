"use client";

import { useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { RefreshCw, ShieldAlert } from "lucide-react";
import { formatFocusAiError, runFocusAiRejudgeLoop } from "@/lib/reviewApi";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { FocusWatchlistSection } from "@/types/review";
import { hasCompleteFocusTiers, reviewHidden } from "../reviewGuards";
import css from "./Briefing.module.css";

export interface FocusAiJudgeBarProps {
  tradeDate: string;
  selectedDay: string;
  changing: boolean;
  historical: boolean;
  isAdmin: boolean;
  hidden: boolean;
  data: FocusWatchlistSection;
  pollIntervalMs?: number;
  maxPollAttempts?: number;
}

function formatCnClock(iso?: string | null): string {
  if (!iso) return "";
  const dt = new Date(iso);
  if (!Number.isFinite(dt.getTime())) return "";
  try {
    return new Intl.DateTimeFormat("zh-CN", {
      timeZone: "Asia/Shanghai",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    }).format(dt);
  } catch {
    return "";
  }
}

function summarizeVerdicts(data: FocusWatchlistSection) {
  const raw = data as Partial<FocusWatchlistSection>;
  const all = [
    ...(Array.isArray(raw.tier_a) ? raw.tier_a : []),
    ...(Array.isArray(raw.tier_b) ? raw.tier_b : []),
    ...(Array.isArray(raw.tier_c) ? raw.tier_c : []),
  ];
  let keep = 0;
  let promote = 0;
  let demote = 0;
  for (const item of all) {
    if (item.ai_verdict === "KEEP") keep += 1;
    else if (item.ai_verdict === "PROMOTE") promote += 1;
    else if (item.ai_verdict === "DEMOTE") demote += 1;
  }
  const rejected = Array.isArray(raw.rejected_items) ? raw.rejected_items.length : 0;
  return { keep, promote, demote, rejected, total: all.length, hasAny: keep + promote + demote + rejected > 0 };
}

function statusMeta(data: FocusWatchlistSection, historical: boolean, counts: ReturnType<typeof summarizeVerdicts>) {
  const judge = data.ai_judge;
  const incompleteArchive =
    data.risk_status !== "READY" || data.risk_version !== 2 || !hasCompleteFocusTiers(data);
  const rawStatus =
    judge?.status ?? (data.risk_status === "UNAVAILABLE" ? "UNAVAILABLE" : historical ? "UNARCHIVED" : "NOT_PUBLISHED");
  const status = incompleteArchive && rawStatus === "COMPLETED" ? "UNAVAILABLE" : rawStatus;
  const emptyReason = judge?.empty_reason ?? null;

  if (status === "COMPLETED") {
    const riskTightened = emptyReason === "RISK_TIGHTENED" || Boolean(judge?.stale);
    if (judge?.model_invoked === false) {
      return {
        dot: "bg-optic",
        pill: "border-optic/35 bg-optic/10 text-ink1",
        title: "量化规则筛选完成",
        reason:
          riskTightened
            ? judge.note || "最新风险已收紧，原入选项已移出展示池。"
            : counts.total === 0
              ? judge.note || "无满足主线与风控门槛的候选标的，未调用联合研判模型。"
              : judge.note || "",
      };
    }
    const provenAllRejected =
      !riskTightened &&
      counts.total === 0 &&
      (emptyReason === "MODEL_ALL_REJECTED" ||
        (emptyReason == null &&
          judge?.model_invoked === true &&
          typeof judge.candidate_count === "number" &&
          judge.candidate_count > 0 &&
          typeof judge.rejected_count === "number" &&
          judge.rejected_count === judge.candidate_count));
    return {
      dot: "bg-optic",
      pill: "border-optic/40 bg-optic/10 text-ink1",
      title: "盘后联合研判已完成",
      reason:
        riskTightened
          ? judge?.note || "最新风险已收紧，原入选项已移出展示池。"
          : provenAllRejected
            ? "联合研判已将全部候选降噪剔除。"
            : "",
    };
  }
  if (status === "BUDGET_CAPPED") {
    return {
      dot: "bg-gold",
      pill: "border-gold/45 bg-gold/10 text-ink1",
      title: "当日研判额度已达上限 · 当前展示量化规则基准视图",
      reason: judge?.note || "已自动切换为量化规则基准视图，风控过滤照常生效。",
    };
  }
  if (status === "DEGRADED") {
    return {
      dot: "bg-gold",
      pill: "border-gold/45 bg-gold/10 text-ink1",
      title: "研判降级 · 当前展示量化规则基准视图",
      reason: judge?.note || "盘后联合研判未通过核验，当前展示量化规则基准视图。",
    };
  }
  if (status === "UNARCHIVED") {
    return {
      dot: "bg-ink2",
      pill: "border-hairline bg-subtle text-ink1",
      title: "历史交易日未归档",
      reason: judge?.note || "该历史交易日无收盘归档记录，暂不展示筛选结论。",
    };
  }
  if (status === "UNAVAILABLE") {
    return {
      dot: "bg-purpleWarn",
      pill: "border-purpleWarn/45 bg-purpleWarn/10 text-ink1",
      title: "收盘研判归档暂不可用",
      reason: judge?.note || "收盘归档暂不可用，已暂停筛选与风险判断。",
    };
  }
  return {
    dot: "bg-ink2",
    pill: "border-hairline bg-subtle text-ink1",
    title: "盘后归档尚未发布 · 暂停筛选",
    reason: judge?.note || "当日收盘资料尚未核齐，暂未生成筛选与风险结论。",
  };
}

export function FocusAiJudgeBar({
  tradeDate,
  selectedDay,
  changing,
  historical,
  isAdmin,
  hidden,
  data,
  pollIntervalMs = 2000,
  maxPollAttempts = 45,
}: FocusAiJudgeBarProps) {
  const queryClient = useQueryClient();
  const pushToast = useTerminalStore((s) => s.pushToast);
  const storeHidden = useTerminalStore(reviewHidden);
  const effectiveHidden = hidden || storeHidden;
  const ownerUserId = useAuthStore((s) => s.authUser?.user_id ?? "");
  const [runPhase, setRunPhase] = useState<"idle" | "submitting" | "polling" | "done">("idle");
  const [errorText, setErrorText] = useState<string | null>(null);

  const epochRef = useRef(0);
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    const cancel = () => {
      epochRef.current += 1;
      abortRef.current?.abort();
      abortRef.current = null;
    };
    cancel();
    setRunPhase("idle");
    setErrorText(null);
    return cancel;
  }, [tradeDate, selectedDay, ownerUserId, effectiveHidden]);

  if (effectiveHidden) return null;

  const judge = data.ai_judge;
  const counts = summarizeVerdicts(data);
  const meta = statusMeta(data, historical, counts);
  const observedClock = formatCnClock(judge?.observed_at);
  const cutoffClock = formatCnClock(judge?.cutoff_at);
  const publishedClock = formatCnClock(judge?.published_at);
  const timeBadges = [
    observedClock ? `观测 ${observedClock}` : "",
    cutoffClock ? `截止 ${cutoffClock}` : "",
    publishedClock ? `发布 ${publishedClock}` : "",
  ].filter(Boolean);

  const quotaNote = data.quota_policy?.note || data.summary?.quota_note || "";
  const dateMismatch = !selectedDay || selectedDay !== tradeDate;
  const busy = runPhase === "submitting" || runPhase === "polling";
  const canRejudge = isAdmin && !historical && !changing && !dateMismatch && !busy;

  const disabledReason = historical
    ? "历史回放视图不支持重新研判"
    : changing || dateMismatch
      ? "交易日切换同步中，请稍候"
      : busy
        ? "联合研判正在执行中"
        : "仅更新复盘关注池，不影响历史账本与已发精选";

  const handleRejudge = async () => {
    if (!canRejudge || reviewHidden()) return;
    const token = useAuthStore.getState().accessToken;
    const startOwner = useAuthStore.getState().authUser?.user_id ?? "";
    if (!token) {
      pushToast({ title: "请先以管理员身份登录", tone: "warn" });
      return;
    }

    const epoch = ++epochRef.current;
    abortRef.current?.abort();
    const ac = new AbortController();
    abortRef.current = ac;
    const startDay = tradeDate;
    const isAlive = () =>
      epochRef.current === epoch &&
      !ac.signal.aborted &&
      !reviewHidden() &&
      (useAuthStore.getState().authUser?.user_id ?? "") === startOwner;

    setRunPhase("submitting");
    setErrorText(null);
    try {
      const progress = await runFocusAiRejudgeLoop({
        tradeDate: startDay,
        getToken: () => useAuthStore.getState().accessToken ?? token,
        signal: ac.signal,
        pollIntervalMs,
        maxPollAttempts,
        onPhase: (phase) => {
          if (isAlive()) setRunPhase(phase);
        },
      });
      if (!isAlive()) return;

      if (progress.status === "COMPLETED") {
        await queryClient.invalidateQueries({ queryKey: ["review", "cycle", startDay] });
        if (!isAlive()) return;
        setRunPhase("done");
        pushToast({
          title: "复盘关注池重新研判已完成",
          description: "仅更新复盘关注池，不影响历史账本与已发精选",
          tone: "success",
        });
        return;
      }

      if (progress.status === "DEGRADED" || progress.status === "BUDGET_CAPPED") {
        await queryClient.invalidateQueries({ queryKey: ["review", "cycle", startDay] });
        if (!isAlive()) return;
        const msg =
          progress.note ||
          (progress.status === "BUDGET_CAPPED"
            ? "当日研判额度已达上限，当前展示量化规则基准视图"
            : "研判已降级，当前展示量化规则基准视图");
        setRunPhase("idle");
        setErrorText(msg);
        pushToast({
          title: msg,
          description: "仅更新复盘关注池，不影响历史账本与已发精选",
          tone: "warn",
        });
        return;
      }

      const failMsg = progress.timedOut
        ? "重新研判等待超时，请稍后手动刷新核对"
        : progress.note || "重新研判执行失败，当前保持量化规则基准视图";
      setRunPhase("idle");
      setErrorText(failMsg);
      pushToast({ title: failMsg, tone: "danger" });
    } catch (err) {
      if (!isAlive() || (err instanceof Error && err.name === "AbortError")) return;
      const msg = formatFocusAiError(err);
      setRunPhase("idle");
      setErrorText(msg);
      pushToast({ title: msg, tone: "danger" });
    }
  };

  return (
    <div className={css.judgeBar} aria-label="盘后联合研判状态">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <span className={`inline-flex items-center gap-1.5 rounded-subtle border px-2 py-0.5 text-[11px] font-semibold ${meta.pill}`}>
            <span className={`h-1.5 w-1.5 shrink-0 rounded-full ${meta.dot}`} aria-hidden />
            <span>{meta.title}</span>
          </span>
          {judge?.status === "COMPLETED" && judge.model_invoked !== false && judge.model_used && (
            <span className="text-[11px] font-medium text-ink1">{judge.model_used}</span>
          )}
          {timeBadges.length > 0 && (
            <span className="font-mono-num text-[11px] text-ink2">{timeBadges.join(" · ")}</span>
          )}
          {judge?.stale && (
            <span className="inline-flex items-center gap-1 rounded-subtle border border-gold/45 bg-gold/10 px-1.5 py-0.5 text-[10px] font-semibold text-ink1">
              <ShieldAlert size={11} aria-hidden />最新风险已收紧
            </span>
          )}
          {counts.hasAny && (
            <span className="font-mono-num text-[11px] text-ink2">
              保留 {counts.keep} · 提权 {counts.promote} · 降级 {counts.demote} · 剔除 {counts.rejected}
            </span>
          )}
        </div>
        {isAdmin && (
          <div className="flex flex-wrap items-center gap-2">
            {(busy || runPhase === "done") && (
              <span className="text-[11px] text-ink2">仅更新复盘关注池，不影响历史账本与已发精选</span>
            )}
            <button
              type="button"
              disabled={!canRejudge}
              aria-busy={busy}
              title={disabledReason}
              onClick={() => void handleRejudge()}
              className={css.rejudgeBtn}
            >
              <RefreshCw size={12} className={busy ? "animate-spin" : ""} aria-hidden />
              <span>
                {runPhase === "submitting"
                  ? "提交研判中…"
                  : runPhase === "polling"
                    ? "联合研判中…"
                    : "重新研判"}
              </span>
            </button>
          </div>
        )}
      </div>

      {meta.reason && <p className="mt-1.5 text-[11px] text-ink2">{meta.reason}</p>}
      {quotaNote && <p className="mt-1 text-[11px] text-ink2">动态配额策略：{quotaNote}</p>}
      {judge?.status === "COMPLETED" && judge.model_invoked !== false && judge.market_mainline_summary && (
        <p className="mt-1.5 border-t border-hairline pt-1.5 text-[12px] text-ink1">
          <span className="font-semibold text-ink2">主线研判摘要：</span>
          {judge.market_mainline_summary}
        </p>
      )}
      {errorText && (
        <p role="alert" className="mt-1.5 rounded-subtle border border-gold/45 bg-gold/10 px-2 py-1 text-[11px] text-ink1">
          {errorText}
        </p>
      )}
    </div>
  );
}
