"use client";

import Link from "next/link";
import { ShieldAlert } from "lucide-react";
import type { CapitalCampsSection } from "@/types/review";
import { BriefingStockActions, StockName, direction, metric, type BriefingActions } from "./BriefingStockActions";
import css from "./Briefing.module.css";

type Props = { data?: CapitalCampsSection; actions: BriefingActions; day: string; historical: boolean };

function CapitalStrip({ data }: { data: CapitalCampsSection }) {
  const sectors = data.sector_money_resonance;
  return (
    <div className={css.sectors}>
      <strong>板块主力共振</strong>
      {sectors.length ? sectors.map((s) => (
        <div key={s.level + s.sector_name}>
          <b>{s.sector_name}</b> <span className={direction(s.mf_net_yi)}>{metric(s.mf_net_yi)}</span>
          <div className="text-ink2">
            近5日 {metric(s.mf_net_5d_yi)}
            {data.has_etf_flow && <> · 行业基金 {metric(s.etf_net_yi)}</>}
          </div>
        </div>
      )) : <span className="text-ink2">当日暂无主力单日与近5日同时净流入的板块记录</span>}
      {!data.has_etf_flow && <span className="text-ink2">行业基金流向待补</span>}
    </div>
  );
}

export function BriefingCapitalCamps({ data, actions, day, historical }: Props) {
  const max = Math.max(0, ...(data?.camps ?? []).map((c) => Math.abs(c.net_yi ?? 0)));
  const ready = data && data.data_date === day;
  const dayQuery = historical ? "&day=" + day : "";
  const href = "/review?tab=hotmoney&sub=lhb" + dayQuery;
  const campHref = (campKey: string) =>
    `/review?tab=hotmoney&sub=daily&camp=${encodeURIComponent(campKey)}${dayQuery}`;
  const flagHref = (flag: "three_day_add" | "resonance") =>
    `/review?tab=hotmoney&sub=daily&flag=${flag}${dayQuery}`;

  return (
    <section className="panel-card" aria-label="五大资金阵营">
      <div className={css.campHeader}>
        {ready && data.has_lhb_data ? (
          <>
            <strong>{data.dominant_style}</strong>
            <p className="text-ink2">{data.dominant_summary}</p>
          </>
        ) : <p>当日龙虎榜席位尚未归档（盘后 17:15 左右更新）</p>}
        <Link className={css.link} href={href}>展开完整龙虎榜 →</Link>
      </div>
      {ready && data.has_lhb_data && (
        <>
          <div className={css.camps}>
            {data.camps.map((c) => (
              <article key={c.camp_key} title={c.note} data-camp={c.camp_key}>
                <div className="flex flex-wrap items-center justify-between gap-1">
                  <Link
                    href={campHref(c.camp_key)}
                    className="font-bold text-ink1 hover:text-optic hover:underline"
                    title={`在当日龙虎榜按「${c.camp_label}」阵营筛选`}
                  >
                    {c.camp_label}
                  </Link>
                  <Link
                    href={campHref(c.camp_key)}
                    className="text-ink2 hover:text-optic hover:underline"
                  >
                    {c.stock_count} 股 →
                  </Link>
                </div>
                <strong className={"font-mono-num " + direction(c.net_yi)}>{metric(c.net_yi)}</strong>
                <div className={css.bar} aria-hidden>
                  <i style={{ width: (max && c.net_yi ? Math.abs(c.net_yi) * 100 / max : 0) + "%",
                    background: c.net_yi && c.net_yi > 0 ? "var(--up)" : "var(--down)" }} />
                </div>
                <div className={css.amounts}>
                  <span>买 {metric(c.buy_yi, "亿", false)}</span><span>卖 {metric(c.sell_yi, "亿", false)}</span>
                </div>
                <p title={c.top_themes.join("、")}>{c.top_themes.join(" · ") || "—"}</p>
                <div className={css.reps}>
                  {c.top_stocks.map((s) => <StockName key={s.symbol} stock={s} actions={actions} />)}
                </div>
              </article>
            ))}
          </div>
          <div className={css.highlights}>
            {(["multi_day_accumulations", "resonance_locks"] as const).map((key) => {
              const flagKey = key === "multi_day_accumulations" ? "three_day_add" : "resonance";
              return (
                <section key={key}>
                  <h3>
                    <Link href={flagHref(flagKey)} className="hover:underline">
                      {key === "multi_day_accumulations" ? "3 日连续加仓" : "机构 + 游资共振锁仓"}
                    </Link>
                    <small>
                      {key === "multi_day_accumulations" ? "近3个龙虎榜日至少2日净买" : "同日净买，持仓待验证"}
                      {" · "}
                      <Link href={flagHref(flagKey)} className="font-semibold text-optic hover:underline">
                        龙虎榜筛选 →
                      </Link>
                    </small>
                  </h3>
                  {!data[key].length && <p className={css.empty}>当日暂无符合条件的标的</p>}
                  {data[key].map((s) => (
                    <div key={s.symbol} className={css.highlight}>
                      <div>
                        <StockName stock={s} actions={actions} />
                        {"days_count" in s
                          ? <span>{s.days_count} 天 · {s.camp_tags.join(" / ")} <b className="text-up">{metric(s.cum_net_yi)}</b></span>
                          : <span>机构 <b className="text-up">{metric(s.inst_net_yi)}</b> 游资 <b className="text-up">{metric(s.hot_net_yi)}</b></span>}
                        <p className="text-ink2">{s.evidence}</p>
                      </div>
                      <BriefingStockActions stock={s} actions={actions} />
                    </div>
                  ))}
                </section>
              );
            })}
          </div>
        </>
      )}
      {ready && <CapitalStrip data={data} />}
      {ready && data.has_lhb_data && (
        <details className={css.traps}>
          <summary>
            <ShieldAlert size={15} />资金排雷警示
            <span>{data.capital_traps.length
              ? Array.from(new Set(data.capital_traps.map((r) => r.trap_label))).join(" · ")
              : "当日龙虎榜未见明显异常排雷样本"}</span>
          </summary>
          {data.capital_traps.map((r) => (
            <div className={css.trap} key={r.symbol + r.trap_type}>
              <b>{r.trap_label}</b><StockName stock={r} actions={actions} />
              <span>{metric(r.amount_yi, " 亿", false)}</span><p>{r.evidence}</p>
            </div>
          ))}
        </details>
      )}
    </section>
  );
}
