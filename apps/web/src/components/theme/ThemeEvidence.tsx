"use client";

import { useMemo, useState } from "react";
import { ChevronRight } from "lucide-react";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import type {
  SectorConstituentsPayload,
  SectorHistoryPayload,
  SectorLifecycleStage,
  SectorResonanceItem,
} from "@/lib/sectorResonanceApi";
import { signedFlow, stageName, STAGE_NAMES, tone } from "./themeDiscovery";
import { themeStageBadgeCls } from "./ThemeSectorSidebar";

const STAGE_COLORS: Record<SectorLifecycleStage, string> = {
  EMERGING: "bg-gold",
  FERMENTING: "bg-optic",
  CROWDED: "bg-purpleWarn",
  NEUTRAL: "bg-ink2/60",
};

type EvidenceProps = {
  row: SectorResonanceItem;
  openStock: (symbol: string) => void;
};

export function ThemeHeading({ row }: Pick<EvidenceProps, "row">) {
  const short = row.history_count != null && row.history_count < 21;
  const applicable = !short && row.discovery_tracks;
  const rank = row.rank_delta_3d;
  return (
    <header className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline bg-panel px-3 py-2.5">
      <div className="flex min-w-0 flex-wrap items-center gap-2">
        <h1 className="text-lg font-semibold leading-tight">{row.sector_name}</h1>
        <b className={`font-mono-num text-lg ${tone(row.avg_pct)}`}>{fmtPct(row.avg_pct)}</b>
        <span
          className={`rounded-subtle border px-1.5 py-0.5 text-[11px] ${themeStageBadgeCls(short ? undefined : row.lifecycle_stage)}`}
        >
          {stageName(row)}
        </span>
        {row.discovery_tracks?.includes("short") && <span className="text-xs text-gold">短线活跃</span>}
        {applicable && row.discovery_tracks?.includes("trend") && (
          <span className="text-xs text-optic">趋势向上</span>
        )}
        {row.related_industry && row.sector_name !== row.related_industry && (
          <span className="text-[11px] text-ink2">关联 {row.related_industry}</span>
        )}
      </div>
      <div className="font-mono-num flex items-center gap-2 text-xs text-ink2">
        <span>
          {row.level === "INDUSTRY" ? "行业" : row.level === "SUPER" ? "大类" : "题材"}共振第{" "}
          <b className="text-ink1">{row.rank_today}</b> 名
        </span>
        {row.history_count != null && row.history_count >= 4 && (
          <span className={tone(rank)}>
            3日 {rank > 0 ? "↑" : rank < 0 ? "↓" : "持平"}
            {rank ? Math.abs(rank) : ""}
          </span>
        )}
        <button
          type="button"
          className="inline-flex h-7 items-center gap-0.5 rounded-subtle bg-optic/10 px-2 text-optic hover:bg-optic/20"
          onClick={() => document.getElementById("theme-stocks")?.scrollIntoView({ block: "start" })}
        >
          成分股 {row.member_total ?? row.member_count}
          <ChevronRight size={12} />
        </button>
      </div>
    </header>
  );
}

function StageHistory({ row }: Pick<EvidenceProps, "row">) {
  const [selectedDate, setSelectedDate] = useState("");
  const series = row.stage_history || [];
  const selected = series.find((d) => d.trade_date === selectedDate) ?? series.at(-1);
  return (
    <div className="rounded-subtle bg-subtle/55 px-2.5 py-2">
      <div className="flex items-center justify-between">
        <h3 className="font-semibold">阶段变化</h3>
        {selected && (
          <span className="font-mono-num text-[11px] text-ink2">
            {selected.trade_date.slice(5)} · {selected.phase || STAGE_NAMES[selected.lifecycle_stage]}
          </span>
        )}
      </div>
      {!selected ? (
        <p className="mt-1 text-[11px] text-ink2">历史样本不足，暂不展示阶段轨迹。</p>
      ) : (
        <>
          <div role="group" aria-label="选择交易日查看阶段" className="mt-1 flex h-10 items-end gap-1">
            {series.map((d) => (
              <button
                key={d.trade_date}
                type="button"
                onClick={() => setSelectedDate(d.trade_date)}
                aria-label={`${d.trade_date} ${STAGE_NAMES[d.lifecycle_stage]} 共振 ${fmtPrice(d.resonance_score, 1)} 分`}
                title={`${d.trade_date} · ${STAGE_NAMES[d.lifecycle_stage]} · 共振第 ${d.rank_today} 名`}
                aria-pressed={d.trade_date === selected.trade_date}
                className="flex h-full min-w-0 max-w-[44px] flex-1 items-end border-b-2 border-transparent pb-0.5 opacity-75 hover:opacity-100 aria-pressed:border-ink1 aria-pressed:opacity-100"
              >
                <span
                  className={`w-full rounded-t-sm ${STAGE_COLORS[d.lifecycle_stage]}`}
                  style={{ height: Math.max(2, Math.min(100, d.resonance_score || 0)) + "%" }}
                />
              </button>
            ))}
          </div>
          <div aria-live="polite" className="font-mono-num mt-1 flex justify-between text-[11px] text-ink2">
            <span>
              {selected.archived ? "归档" : "复算"} {fmtPrice(selected.resonance_score, 1)}
            </span>
            <span>第 {selected.rank_today} 名</span>
            <span>红盘 {fmtPct(selected.red_ratio_pct, 0, false)}</span>
          </div>
        </>
      )}
    </div>
  );
}

export function ThemeEvidence({
  row,
  openStock,
  members,
  loading,
}: EvidenceProps & {
  members?: SectorConstituentsPayload;
  loading: boolean;
}) {
  const [trendView, setTrendView] = useState(false);
  const leaders = useMemo(() => {
    if (trendView) {
      return (members?.trend_leaders ?? []).map((s) => ({
        ...s,
        gain: s.ret_5d_pct,
        metric: fmtPrice(s.amount_yi, 1) + "亿",
      }));
    }
    return (row.core_leaders ?? []).map((s) => ({
      ...s,
      gain: s.pct_chg,
      metric: s.boards > 0 ? s.boards + "板" : fmtPrice(s.amount_yi, 1) + "亿",
    }));
  }, [trendView, members, row.core_leaders]);
  const length = row.history_count;
  const valid = length == null || length >= 21;
  return (
    <aside className="min-w-0 space-y-2 bg-panel p-3 text-xs">
      <div className="flex items-center justify-between">
        <h2 className="font-semibold">{row.phase || "主线依据"}</h2>
        <span className="font-mono-num text-ink2">
          共振 <b className="text-base text-optic">{fmtPrice(row.resonance_score, 1)}</b> 分
        </span>
      </div>
      <p className="text-[11px] leading-[1.6] text-ink2">
        {valid ? row.reason_brief || "本期尚无更多共振依据。" : "不足 21 个交易日，暂不判定趋势及主线阶段。"}
      </p>
      <dl className="font-mono-num grid grid-cols-2 gap-x-3 gap-y-1.5 text-[11px] text-ink2">
        <div className="flex justify-between">
          <dt>红盘</dt>
          <dd className="text-ink1">
            {row.adv_count}/{row.member_count}
          </dd>
        </div>
        <div className="flex justify-between">
          <dt>涨停</dt>
          <dd className="text-ink1">{row.has_limits === false ? "待补" : row.zt_cnt + " 家"}</dd>
        </div>
        {[5, 20].map((n) => {
          const v = length != null && length <= n ? undefined : n === 5 ? row.rs_5d_pct : row.rs_20d_pct;
          return (
            <div key={n} className="flex justify-between" title="相对全市场等权涨跌幅">
              <dt>{n}日超额</dt>
              <dd className={tone(v)}>{fmtPct(v)}</dd>
            </div>
          );
        })}
      </dl>
      <StageHistory key={row.sector_code} row={row} />
      <div className="flex items-center justify-between">
        <h3 className="font-semibold">核心阵容</h3>
        <div className="flex rounded-subtle bg-subtle p-0.5" role="group" aria-label="核心阵容视角">
          {[false, true].map((trend) => (
            <button
              key={String(trend)}
              type="button"
              aria-pressed={trendView === trend}
              onClick={() => setTrendView(trend)}
              className="h-7 rounded-subtle px-2 text-[11px] text-ink2 aria-pressed:bg-optic/15 aria-pressed:text-optic"
            >
              {trend ? "趋势" : "短线"}
            </button>
          ))}
        </div>
      </div>
      <p className="font-mono-num text-[11px] text-ink2">
        {trendView
          ? `全板块 ${members?.trend_count ?? "—"} 只可比 · 5 日正涨幅前五`
          : "连板优先 · 兼顾当日涨幅与成交"}
      </p>
      {!leaders.length ? (
        <p className="text-xs text-ink2">{trendView && loading ? "正在载入…" : "暂无匹配样本"}</p>
      ) : (
        <div>
          {leaders.map((s) => (
            <button
              key={s.symbol}
              data-preview-symbol={s.symbol}
              data-stock-name={s.name}
              type="button"
              onClick={() => openStock(s.symbol)}
              className="flex h-7 w-full items-center gap-1 text-left hover:bg-subtle hover:text-optic"
            >
              <span className="min-w-0 flex-1 truncate font-medium">{s.name}</span>
              <span className="font-mono-num text-[11px] text-ink2">{s.metric}</span>
              <span className={`font-mono-num w-16 text-right font-semibold ${tone(s.gain)}`}>
                {fmtPct(s.gain)}
              </span>
              <ChevronRight className="text-ink2" size={12} />
            </button>
          ))}
        </div>
      )}
    </aside>
  );
}

export function ThemeCapital({
  row,
  history,
  openStock,
}: EvidenceProps & { history?: SectorHistoryPayload }) {
  const cap = history?.capital_summary;
  const seats = cap?.lhb_active_stocks ?? [];
  const news = history?.catalysts ?? [];
  const net = row.has_mf === false || (row.has_mf == null && !row.mf_net_yi) ? undefined : row.mf_net_yi;
  const sum =
    row.has_mf_5d === false || (row.has_mf_5d == null && !row.mf_net_5d_yi) ? undefined : row.mf_net_5d_yi;
  return (
    <div className="bg-panel text-xs">
      <dl className="font-mono-num grid grid-cols-2 gap-2 px-3 py-2.5 text-[11px] text-ink2 sm:grid-cols-4">
        <div>
          <dt>当日成交额</dt>
          <dd className="mt-0.5 text-[13px] font-semibold text-ink1">{fmtPrice(row.amount_yi, 2)}亿</dd>
        </div>
        <div>
          <dt>成交占全市场</dt>
          <dd className="mt-0.5 text-[13px] font-semibold text-ink1">
            {fmtPct(row.mkt_amt_share_pct, 2, false)}
            {cap?.mkt_share_delta_5d != null && (history?.series.length ?? 0) >= 5 && (
              <span
                className={`ml-1 text-[11px] ${tone(cap.mkt_share_delta_5d)}`}
                title="较近五日首日变化（百分点）"
              >
                {fmtPct(cap.mkt_share_delta_5d)}
              </span>
            )}
          </dd>
        </div>
        <div>
          <dt>当日主力净流入</dt>
          <dd className={`mt-0.5 text-[13px] font-semibold ${tone(net)}`}>
            {net == null ? "待补充" : signedFlow(net)}
          </dd>
        </div>
        <div>
          <dt>近 5 日主力净流入</dt>
          <dd className={`mt-0.5 text-[13px] font-semibold ${tone(sum)}`}>
            {sum == null ? "待补充" : signedFlow(sum)}
          </dd>
        </div>
      </dl>
      <details className="border-t border-hairline px-3 text-[11px] leading-5 text-ink2">
        <summary className="cursor-pointer py-1.5 text-ink2 hover:text-optic">
          近期催化 {news.length || "暂无"} · 龙虎榜活跃股 {seats.length || "暂无"} · 查看判定依据
        </summary>
        <div className="space-y-1 pb-2">
          {news.map((c) => (
            <p key={c.trade_date + c.title}>
              <span className="font-mono-num mr-2">{c.trade_date}</span>
              {c.title}
            </p>
          ))}
          {cap?.etf_name && (
            <p>
              {cap.etf_name} 近 5 日资金{" "}
              <span className="font-mono-num">{signedFlow(cap.etf_net_5d_yi)}</span>
            </p>
          )}
          {seats.length > 0 && (
            <>
              <p className="font-mono-num">
                近 5 日龙虎榜 · 游资 {signedFlow(cap?.lhb_hotmoney_5d_yi)} · 机构{" "}
                {signedFlow(cap?.lhb_inst_5d_yi)}
              </p>
              <div className="flex flex-wrap gap-2">
                {seats.map((s) => (
                  <button
                    key={s.symbol}
                    data-preview-symbol={s.symbol}
                    data-stock-name={s.name}
                    type="button"
                    onClick={() => openStock(s.symbol)}
                    className="rounded-subtle bg-subtle px-2 py-1 hover:text-optic"
                  >
                    {s.name} <span className={`font-mono-num ${tone(s.net_yi)}`}>{signedFlow(s.net_yi)}</span>{" "}
                    {s.tags[0]}
                  </button>
                ))}
              </div>
            </>
          )}
          <p>
            板块超额以全市场等权涨跌幅为基准，走势图对照单独标注的指数。短线要求当日存在涨停，趋势要求站上 20
            日线且 5 日和 20 日超额均为正。
          </p>
          <p>
            阶段按当前成分回看，柱高代表共振分。先排查拥挤风险，再看共振前五。正式主线需达到 64 分、站上 10
            日线，并满足短期强度及扩散或资金条件。早期起势需达到 54 分且出现增强信号。
          </p>
          <p>催化计数可能包含关联行业报道。行情、资金及榜单数据分开更新，缺失指标单独标注。</p>
        </div>
      </details>
    </div>
  );
}
