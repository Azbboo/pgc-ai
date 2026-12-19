"use client";

import type { ReactNode } from "react";
import Link from "next/link";
import { Copy, TrendingUp } from "lucide-react";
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
  historical: boolean;
  onSelectDate: (day: string) => void;
  actions: BriefingActions;
  market: ReactNode;
  risk: ReactNode;
}

function Heading({ index, title }: { index: string; title: string }) {
  return <h2 className={css.heading}><span>{index}</span>{title}</h2>;
}

export function DailyReviewBriefing({ data, historical, onSelectDate, actions, market, risk }: Props) {
  const day = data.trade_date;
  const pushToast = useTerminalStore((s) => s.pushToast);
  const text = data.play_script?.full_review_text;
  const camps = data.capital_camps?.data_date === day ? data.capital_camps : undefined;
  const copy = async () => {
    if (!text || actions.hidden || reviewHidden()) return;
    const ok = await copyTextSafe(text, () => !reviewHidden());
    pushToast({ title: ok ? "盘后简报已复制" : "未能复制简报，请检查剪贴板权限", tone: ok ? "success" : "warn" });
  };

  if (actions.hidden) {
    return (
      <div data-briefing={day} className={css.briefing}>
        <header className={css.head}>
          <h1>每日盘后实战简报</h1>
          <button type="button" disabled>一键复制简报</button>
        </header>
        <SOPWizard tradeDate={day} />
      </div>
    );
  }
  return (
    <div data-briefing={day} className={css.briefing}>
      <header className={css.head}>
        <div>
          <time>{day}</time>
          <h1>每日盘后实战简报</h1>
          <b>{data.emotion_header.stage_label || "情绪待补"}</b>
          {camps?.has_lhb_data && <span>{camps.dominant_style}</span>}
        </div>
        <div>
          <button type="button" disabled={!text || actions.hidden} onClick={copy}>
            <Copy size={14} />一键复制简报
          </button>
          <Link href="/plan" className={css.link}>前往今日预案 →</Link>
        </div>
      </header>
      <Heading index="01" title="市场情绪与量能总判" />
      <ReviewPulse day={day} header={data.emotion_header} select={onSelectDate} />
      <Heading index="02" title="主线方向与连板高度" />
      {market}
      <Heading index="03" title="五大资金阵营与资金排雷" />
      <BriefingCapitalCamps day={day} historical={historical} data={camps} actions={actions} />
      <Heading index="04" title="次日 3+1 分层关注池" />
      <BriefingFocusPool key={day} data={data.focus_watchlist} actions={actions} />
      <section className="panel-card mt-3 min-w-0">
        <header className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline px-3 py-2">
          <h3 className="text-sm font-bold">次日计划 · 观察与执行清单</h3>
          <Link href={"/screener?mode=auction&day=" + day} className={css.link}>
            <TrendingUp size={14} />查看当日集合竞价
          </Link>
        </header>
        <SOPWizard tradeDate={day} playScript={data.play_script} blocked={actions.avoid} />
      </section>
      <Heading index="05" title="当日回撤跌停与实盘成交纪律" />
      <div className="grid items-start gap-3 lg:grid-cols-2">
        {risk}
        <ReviewDayFillsCard tradeDate={day} />
      </div>
    </div>
  );
}
