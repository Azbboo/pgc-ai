"use client";

import { useState } from "react";
import type { FocusWatchlistSection } from "@/types/review";
import { BriefingStockActions, StockName, direction, metric, type BriefingActions } from "./BriefingStockActions";
import css from "./Briefing.module.css";

const groups = [
  ["tier_a", "A 合力核心"], ["tier_b", "B 趋势低吸"], ["tier_c", "C 竞价弱转强"], ["avoid_zone", "避雷区"],
] as const;
type Filter = "all" | typeof groups[number][0];

export function BriefingFocusPool({ data, actions }: { data?: FocusWatchlistSection; actions: BriefingActions }) {
  const [filter, select] = useState<Filter>("all");
  if (!data) return <p className={"panel-card " + css.empty}>当日关注池尚未归档</p>;
  return (
    <section className="panel-card" aria-label="次日分层关注池">
      <header className={css.poolHead}>
        <div className={css.filter} role="group" aria-label="关注池筛选">
          <button type="button" onClick={() => select("all")} aria-pressed={filter === "all"}>全部</button>
          {groups.map(([key, label]) => (
            <button key={key} type="button" aria-pressed={filter === key} onClick={() => select(key)}>
              {label} <b>{data[key].length}</b>
            </button>
          ))}
        </div>
        <p>{data.summary.emotion_stance}</p>
      </header>
      {groups.map(([key, label]) => (filter === "all" || filter === key) && (
        <section key={key} aria-label={label} className={key === "avoid_zone" ? css.avoid : css.tier}>
          <h3>{label}{key === "avoid_zone" && " · 明日禁止接力"}</h3>
          {!data[key].length && <p className={css.empty}>当日暂无符合条件的标的</p>}
          {data[key].map((s) => (
            <article key={s.symbol} className={css.focusRow}>
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <StockName stock={s} actions={actions} />
                  <span className="font-mono-num text-ink2">{s.code}</span>
                  <b className={"font-mono-num " + direction(s.pct_chg)}>{metric(s.pct_chg, "%")}</b>
                </div>
                {("badges" in s ? s.badges : s.tags).map((badge) => <span key={badge} className={css.badge}>{badge}</span>)}
              </div>
              <div>
                {"watch_anchor" in s ? (
                  <><p>{s.watch_anchor}</p><p className="text-ink2">{s.evidence}</p></>
                ) : <p>{s.reason}</p>}
              </div>
              <p className={css.risk}>{s.risk_line}</p>
              <BriefingStockActions stock={s} actions={actions} tactical avoid={key === "avoid_zone"} />
            </article>
          ))}
        </section>
      ))}
    </section>
  );
}
