"use client";

import { useState } from "react";
import { AlertTriangle } from "lucide-react";
import type { FocusAiVerdict, FocusStock, FocusWatchlistSection } from "@/types/review";
import { hasCompleteFocusTiers } from "../reviewGuards";
import { BriefingRejectedAudit } from "./BriefingRejectedAudit";
import { BriefingStockActions, StockName, direction, metric, type BriefingActions } from "./BriefingStockActions";
import { FocusAiJudgeBar } from "./FocusAiJudgeBar";
import css from "./Briefing.module.css";

const groups = [
  ["tier_a", "A 合力核心"], ["tier_b", "B 趋势低吸"], ["tier_c", "C 竞价弱转强"], ["avoid_zone", "避雷区"],
] as const;
type Filter = "all" | typeof groups[number][0];

const VERDICT_META: Record<FocusAiVerdict, { label: string; dot: string; cls: string }> = {
  KEEP: {
    label: "核验保留",
    dot: "bg-optic",
    cls: "border-optic/35 bg-optic/10 text-ink1",
  },
  PROMOTE: {
    label: "重点提权",
    dot: "bg-up",
    cls: "border-up/40 bg-up/10 text-ink1",
  },
  DEMOTE: {
    label: "审慎降级",
    dot: "bg-gold",
    cls: "border-gold/45 bg-gold/10 text-ink1",
  },
};

export interface BriefingFocusPoolProps {
  day?: string;
  selectedDay?: string;
  changing?: boolean;
  historical?: boolean;
  isAdmin?: boolean;
  data?: FocusWatchlistSection;
  actions: BriefingActions;
}

function FocusStockMeta({ stock, softWarn }: { stock: FocusStock; softWarn: boolean }) {
  const verdict = stock.ai_verdict ? VERDICT_META[stock.ai_verdict] : null;
  return (
    <div className="mt-1 flex flex-wrap items-center gap-1">
      {stock.mainline_tag && (
        <span className="rounded-subtle border border-hairline bg-subtle px-1.5 py-0.5 text-[10px] font-semibold text-ink1">
          {stock.mainline_tag}
        </span>
      )}
      {stock.mainline_role && (
        <span className="rounded-subtle border border-hairline bg-subtle px-1.5 py-0.5 text-[10px] text-ink2">
          {stock.mainline_role}
        </span>
      )}
      {verdict && (
        <span className={`inline-flex items-center gap-1 rounded-subtle border px-1.5 py-0.5 text-[10px] font-semibold ${verdict.cls}`}>
          <span className={`h-1.5 w-1.5 rounded-full ${verdict.dot}`} aria-hidden />
          <span>{verdict.label}</span>
        </span>
      )}
      {softWarn && (
        <span className="inline-flex items-center gap-1 rounded-subtle border border-gold/55 bg-gold/10 px-1.5 py-0.5 text-[10px] font-semibold text-ink1">
          <AlertTriangle size={10} aria-hidden />
          <span>断板风险提示 · 切勿盲追</span>
        </span>
      )}
      {stock.badges.map((badge) => (
        <span key={badge} className={`${css.badge} !m-0 !py-0.5 !px-1.5 !text-[10px]`}>{badge}</span>
      ))}
    </div>
  );
}

export function BriefingFocusPool({
  day = "",
  selectedDay = day,
  changing = false,
  historical = false,
  isAdmin = false,
  data,
  actions,
}: BriefingFocusPoolProps) {
  const [filter, select] = useState<Filter>("all");
  if (actions.hidden) return null;
  if (!data) return <p className={"panel-card " + css.empty}>当日关注池尚未归档</p>;

  const raw = data as Partial<FocusWatchlistSection>;
  const hasRequiredTiers = hasCompleteFocusTiers(raw);
  const tierA = Array.isArray(raw.tier_a) ? raw.tier_a : [];
  const tierB = Array.isArray(raw.tier_b) ? raw.tier_b : [];
  const tierC = Array.isArray(raw.tier_c) ? raw.tier_c : [];
  const avoidZone = Array.isArray(raw.avoid_zone) ? raw.avoid_zone : [];
  const rejectedItems = Array.isArray(raw.rejected_items) ? raw.rejected_items : [];
  const groupData = { tier_a: tierA, tier_b: tierB, tier_c: tierC, avoid_zone: avoidZone };
  const totalCandidates = tierA.length + tierB.length + tierC.length;

  const judge = raw.ai_judge;
  const judgeStatus = judge?.status;
  const emptyReason = judge?.empty_reason ?? null;
  const isUnavailableState =
    actions.riskReady === false ||
    raw.risk_status !== "READY" ||
    raw.risk_version !== 2 ||
    !hasRequiredTiers ||
    emptyReason === "NOT_PUBLISHED" ||
    emptyReason === "UNAVAILABLE" ||
    emptyReason === "UNARCHIVED" ||
    judgeStatus === "NOT_PUBLISHED" ||
    judgeStatus === "UNAVAILABLE" ||
    judgeStatus === "UNARCHIVED";

  const provenModelAllRejected =
    !judge?.stale &&
    (emptyReason === "MODEL_ALL_REJECTED" ||
      (emptyReason == null &&
        judge?.model_invoked === true &&
        typeof judge.candidate_count === "number" &&
        judge.candidate_count > 0 &&
        typeof judge.rejected_count === "number" &&
        judge.rejected_count === judge.candidate_count));

  const emptyBannerText = isUnavailableState
    ? judgeStatus === "NOT_PUBLISHED" || emptyReason === "NOT_PUBLISHED"
      ? "当日收盘归档尚未发布，暂不展示筛选结论与次日关注名单"
      : judgeStatus === "UNARCHIVED" || emptyReason === "UNARCHIVED"
        ? "该历史交易日未归档，暂不展示筛选结论"
        : "收盘归档暂不可用，已暂停筛选与风险判断"
    : emptyReason === "RISK_TIGHTENED" || Boolean(judge?.stale)
      ? "受最新风控收紧影响，原入选项已移出展示池，请以风险提示为准"
      : provenModelAllRejected
        ? "联合研判完成 · 候选全部降噪剔除，严守空仓纪律"
        : emptyReason === "RULE_EMPTY" || judge?.model_invoked === false
          ? "量化规则筛选完成 · 无达标标的，严守空仓纪律"
          : "今日无满足主线与风控门槛的次日关注标的，严守空仓纪律";

  return (
    <section className="panel-card" aria-label="次日分层关注池">
      <FocusAiJudgeBar
        tradeDate={day}
        selectedDay={selectedDay}
        changing={changing}
        historical={historical}
        isAdmin={isAdmin}
        hidden={actions.hidden}
        data={data}
      />
      <header className={css.poolHead}>
        <div className={css.filter} role="group" aria-label="关注池筛选">
          <button type="button" onClick={() => select("all")} aria-pressed={filter === "all"}>全部</button>
          {groups.map(([key, label]) => (
            <button key={key} type="button" aria-pressed={filter === key} onClick={() => select(key)}>
              {label} <b>{groupData[key].length}</b>
            </button>
          ))}
        </div>
        <p>{raw.summary?.emotion_stance ?? ""}</p>
      </header>

      {(isUnavailableState || (totalCandidates === 0 && filter === "all")) && (
        <div className={css.vacuumNote} role="status">
          {emptyBannerText}
        </div>
      )}

      {groups.map(([key, label]) => (filter === "all" || filter === key) && (
        <section key={key} aria-label={label} className={key === "avoid_zone" ? css.avoid : css.tier}>
          <h3>{label}{key === "avoid_zone" && " · 明日禁止接力"}</h3>
          {!groupData[key].length && <p className={css.empty}>当日暂无符合条件的标的</p>}
          {groupData[key].map((s) => {
            const isFocus = "watch_anchor" in s;
            const softWarn = isFocus && Boolean(actions.softWarnings?.has(s.symbol.toUpperCase()));
            return (
              <article key={s.symbol} className={css.focusRow}>
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <StockName stock={s} actions={actions} />
                    <span className="font-mono-num text-ink2">{s.code}</span>
                    <b className={"font-mono-num " + direction(s.pct_chg)}>{metric(s.pct_chg, "%")}</b>
                  </div>
                  {isFocus ? (
                    <FocusStockMeta stock={s} softWarn={softWarn} />
                  ) : (
                    s.tags.map((badge) => <span key={badge} className={css.badge}>{badge}</span>)
                  )}
                </div>
                <div className="min-w-0">
                  {isFocus ? (
                    <>
                      <p>{s.watch_anchor}</p>
                      <p className="text-ink2">{s.evidence}</p>
                      {s.ai_reason && (
                        <p className="mt-1 line-clamp-2 text-[11px] text-ink1" title={s.ai_reason}>
                          <span className="text-ink2">研判理由：</span>
                          {s.ai_reason}
                        </p>
                      )}
                    </>
                  ) : (
                    <p>{s.reason}</p>
                  )}
                </div>
                <div className="min-w-0">
                  <p className={css.risk}>{s.risk_line}</p>
                  {isFocus && s.invalidation && (
                    <p className="mt-1 text-[11px] text-ink2" title={s.invalidation}>
                      失效位：{s.invalidation}
                    </p>
                  )}
                </div>
                <BriefingStockActions stock={s} actions={actions} tactical avoid={key === "avoid_zone"} />
              </article>
            );
          })}
        </section>
      ))}
      <BriefingRejectedAudit items={rejectedItems} actions={actions} />
    </section>
  );
}
