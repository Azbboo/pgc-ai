"use client";

import type { ReactNode } from "react";
import Link from "next/link";
import { Copy, TrendingUp } from "lucide-react";
import { PanelHeader } from "@/components/shared/PanelHeader";
import { copyTextSafe } from "@/lib/formatters";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { HotmoneyReviewPayload } from "@/types/review";
import { ReviewDayFillsCard } from "../ReviewDayFillsCard";
import { ReviewPulse } from "../ReviewPulse";
import { reviewHidden } from "../reviewGuards";
import { SOPWizard } from "../SOPWizard";
import { BriefingCapitalCamps } from "./BriefingCapitalCamps";
import { BriefingFocusPool } from "./BriefingFocusPool";
import type { BriefingActions } from "./BriefingStockActions";
import css from "./Briefing.module.css";

interface Props {
  data: HotmoneyReviewPayload;
  selectedDay?: string;
  changing?: boolean;
  historical: boolean;
  isAdmin?: boolean;
  onSelectDate: (day: string) => void;
  actions: BriefingActions;
  market: ReactNode;
  risk: ReactNode;
}

const VERDICT_LABEL: Record<string, string> = {
  KEEP: "核验保留",
  PROMOTE: "重点提权",
  DEMOTE: "审慎降级",
};

export function composeBriefingCopyText(data: HotmoneyReviewPayload): string {
  const base = data.play_script?.full_review_text ?? "";
  if (!base) return "";
  const focus = data.focus_watchlist;
  if (!focus) return base;
  const judge = focus.ai_judge;
  const allPicks = [
    ...(Array.isArray(focus.tier_a) ? focus.tier_a : []),
    ...(Array.isArray(focus.tier_b) ? focus.tier_b : []),
    ...(Array.isArray(focus.tier_c) ? focus.tier_c : []),
  ];
  const annotatedPicks = allPicks.filter((s) => s.ai_verdict || s.ai_reason || s.invalidation);
  const rejected = Array.isArray(focus.rejected_items) ? focus.rejected_items : [];
  if (!judge && !annotatedPicks.length && !rejected.length) return base;

  const extra: string[] = ["", "【盘后联合研判与 3+1 补充依据】"];
  if (judge) {
    const statusLabel =
      judge.status === "COMPLETED"
        ? judge.model_invoked === false
          ? "量化规则筛选完成"
          : "已完成"
        : judge.status === "BUDGET_CAPPED"
          ? "当日额度达上限（量化规则基准视图）"
          : judge.status === "DEGRADED"
            ? "已降级（量化规则基准视图）"
            : "尚未定格（量化规则基准视图）";
    extra.push(`研判状态：${statusLabel}${judge.note ? ` · ${judge.note}` : ""}`);
    if (judge.market_mainline_summary) {
      extra.push(`主线摘要：${judge.market_mainline_summary}`);
    }
  }
  const quotaNote = focus.quota_policy?.note || focus.summary?.quota_note;
  if (quotaNote) extra.push(`动态配额：${quotaNote}`);
  for (const s of annotatedPicks) {
    const verdictText = s.ai_verdict ? `【${VERDICT_LABEL[s.ai_verdict] ?? s.ai_verdict}】` : "";
    const roleText = s.mainline_role ? ` · ${s.mainline_role}` : "";
    const reasonText = s.ai_reason ? ` 理由：${s.ai_reason}` : "";
    const invText = s.invalidation ? ` 失效位：${s.invalidation}` : "";
    extra.push(`  - ${s.name}（${s.code}）${verdictText}${roleText}${reasonText}${invText}`);
  }
  if (rejected.length) {
    extra.push("已剔除降噪审计：");
    for (const r of rejected) {
      extra.push(`  - ${r.name}（${r.code}）${r.ai_reason}`);
    }
  }
  return base + "\n" + extra.join("\n");
}

function Heading({ index, title }: { index: string; title: string }) {
  return <h2 className={css.heading}><span>{index}</span>{title}</h2>;
}

export function DailyReviewBriefing({
  data,
  selectedDay,
  changing = false,
  historical,
  isAdmin = false,
  onSelectDate,
  actions,
  market,
  risk,
}: Props) {
  const day = data.trade_date;
  const pushToast = useTerminalStore((s) => s.pushToast);
  const hasCopyableText = Boolean(data.play_script?.full_review_text);
  const camps = data.capital_camps?.data_date === day ? data.capital_camps : undefined;
  const copy = async () => {
    if (!hasCopyableText || actions.hidden || reviewHidden()) return;
    const payload = composeBriefingCopyText(data);
    if (!payload || reviewHidden()) return;
    const ok = await copyTextSafe(payload, () => !reviewHidden());
    pushToast({ title: ok ? "盘后简报已复制" : "未能复制简报，请检查剪贴板权限", tone: ok ? "success" : "warn" });
  };

  if (actions.hidden) {
    return (
      <div aria-label="每日盘后实战简报" data-briefing={day} className={css.briefing}>
        <header className={css.head}>
          <button type="button" disabled>一键复制简报</button>
        </header>
        <SOPWizard tradeDate={day} />
      </div>
    );
  }
  return (
    <div aria-label="每日盘后实战简报" data-briefing={day} className={css.briefing}>
      <header className={css.head}>
        <div>
          <time>{day}</time>
          <b>{data.emotion_header?.stage_label || "情绪待补"}</b>
          {camps?.has_lhb_data && <span>{camps.dominant_style}</span>}
        </div>
        <div>
          <button type="button" disabled={!hasCopyableText || actions.hidden} onClick={copy}>
            <Copy size={14} />一键复制简报
          </button>
          <Link href="/trade?tab=plan" className={css.link}>前往今日预案 →</Link>
        </div>
      </header>
      <Heading index="01" title="市场情绪与量能总判" />
      <ReviewPulse day={day} header={data.emotion_header} select={onSelectDate} />
      <Heading index="02" title="主线方向与连板高度" />
      {market}
      <Heading index="03" title="五大资金阵营与资金排雷" />
      <BriefingCapitalCamps day={day} historical={historical} data={camps} actions={actions} />
      <Heading index="04" title="次日 3+1 分层关注池" />
      <BriefingFocusPool
        key={day}
        day={day}
        selectedDay={selectedDay ?? day}
        changing={changing}
        historical={historical}
        isAdmin={isAdmin}
        data={data.focus_watchlist}
        actions={actions}
      />
      <section className="panel-card mt-3 min-w-0">
        <PanelHeader title="次日计划 · 观察与执行清单" actions={
          <Link href={"/screener?mode=auction&day=" + day} className={css.link}>
            <TrendingUp size={14} />查看当日集合竞价
          </Link>
        } />
        <SOPWizard
          tradeDate={day}
          playScript={data.play_script}
          blocked={actions.avoid}
          riskReady={actions.riskReady !== false}
          riskReason={actions.riskReason}
        />
      </section>
      <Heading index="05" title="当日回撤跌停与实盘成交纪律" />
      <div className="grid items-start gap-3 lg:grid-cols-2">
        {risk}
        <ReviewDayFillsCard tradeDate={day} />
      </div>
    </div>
  );
}
