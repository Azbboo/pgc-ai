"use client";

import { AlertTriangle, ArrowUpRight, Crown, Flame, GitBranch, GitCommitHorizontal, Plus, Sparkles } from "lucide-react";
import { fmtPct } from "@/lib/formatters";
import { useTerminalStore, type QuickViewQueueContext } from "@/stores/useTerminalStore";
import type {
  BrokenBoardWatchItem,
  LadderGapBucket,
  MainlineAnatomyItem,
  SpaceDragonItem,
  YesterdayHighFeedbackItem,
} from "@/types/terminal";

function roleBadgeClass(tone: string): string {
  if (tone === "up") return "border-up/45 bg-up/15 text-up";
  if (tone === "gold") return "border-gold/45 bg-gold/15 text-gold";
  if (tone === "purple") return "border-purpleWarn/45 bg-purpleWarn/15 text-purpleWarn";
  if (tone === "down") return "border-down/45 bg-down/15 text-down";
  return "border-optic/45 bg-optic/15 text-optic";
}

function tierBadgeClass(tier: string): string {
  if (tier === "持续主线") return "bg-up/20 text-up border-up/50 font-bold";
  if (tier === "主线发酵") return "bg-gold/15 text-gold border-gold/45 font-bold";
  if (tier === "新启动试错") return "bg-optic/15 text-optic border-optic/45 font-semibold";
  if (tier === "超跌反抽") return "bg-down/15 text-down border-down/50 font-bold";
  return "bg-subtle text-ink2 border-hairline";
}

interface MainlineHeightPanelProps {
  mainlines: MainlineAnatomyItem[];
  spaceDragons: SpaceDragonItem[];
  yesterdayFeedback: YesterdayHighFeedbackItem[];
  brokenBoardWatch?: BrokenBoardWatchItem[];
  ladderGaps: LadderGapBucket[];
  gapAlert: string;
  relayDifficulty: string;
  relayVerdict: string;
  sopPicks: string[];
  onSelectStock: (symbol: string, queueCtx?: QuickViewQueueContext) => void;
  onAddToPlan: (symbol: string, name: string) => void;
  onJumpTheme?: (themeName: string) => void;
  onJumpDiffusion?: (themeName: string) => void;
}

/**
 * Left Sub-Tab 1: Mainline Capital Game Dissection (Left) + Space Dragon & Relay Feedback (Right).
 */
export function MainlineHeightPanel({
  mainlines,
  spaceDragons,
  yesterdayFeedback,
  brokenBoardWatch = [],
  ladderGaps,
  gapAlert,
  relayDifficulty,
  relayVerdict,
  sopPicks,
  onSelectStock,
  onAddToPlan,
  onJumpTheme,
  onJumpDiffusion,
}: MainlineHeightPanelProps) {
  const openStockContextMenu = useTerminalStore((s) => s.openStockContextMenu);

  const allMainlineRoleQueue: QuickViewQueueContext = {
    title: "主线核心角色",
    items: mainlines.flatMap((ml) =>
      ml.roles.map((r) => ({
        symbol: r.symbol,
        name: r.name,
        tag: `${ml.theme_name} · ${r.role}`,
      }))
    ),
  };

  const spaceDragonQueue: QuickViewQueueContext = {
    title: "空间高度标杆",
    items: spaceDragons.map((d) => ({
      symbol: d.symbol,
      name: d.name,
      tag: `${d.boards}板 · ${d.seal_quality}`,
    })),
  };

  const yesterdayQueue: QuickViewQueueContext = {
    title: "昨日高标今日反馈",
    items: yesterdayFeedback.map((y) => ({
      symbol: y.symbol,
      name: y.name,
      tag: `昨${y.pre_boards}板 · ${y.feedback_tag}`,
    })),
  };
  return (
    <div className="grid min-h-0 flex-1 grid-cols-1 divide-y divide-hairline overflow-hidden xl:grid-cols-12 xl:divide-x xl:divide-y-0">
      {/* LEFT 7 COLS: Mainline / Sub-line Capital Game Anatomy */}
      <div className="flex min-h-0 flex-col overflow-hidden bg-app xl:col-span-7">
        <div className="flex items-center justify-between border-b border-hairline bg-rail px-3.5 py-1.5 text-xs">
          <span className="flex items-center gap-1.5 font-bold text-ink1">
            <Flame className="h-3.5 w-3.5 text-up" />
            主线/支线资金博弈解剖
          </span>
          <span className="text-[10.5px] text-ink2">拆解点火先锋 · 容量中军 · 20cm弹性 · 真实催化</span>
        </div>

        <div className="min-h-0 flex-1 divide-y divide-hairline overflow-y-auto">
          {mainlines.length === 0 ? (
            <div className="py-12 text-center text-xs text-ink2">暂无该交易日主线博弈数据</div>
          ) : (
            mainlines.map((ml) => (
              <div key={ml.theme_symbol} className="space-y-2 px-3.5 py-2.5 hover:bg-subtle/30">
                {/* Mainline Header */}
                <div className="flex items-center justify-between gap-2">
                  <div className="flex min-w-0 flex-wrap items-center gap-1.5">
                    <span
                      className={`font-mono-num flex h-4 w-4 shrink-0 items-center justify-center rounded text-[10px] font-bold ${
                        ml.tier_tag === "持续主线" || ml.tier_tag === "主线发酵"
                          ? "bg-up/20 text-up"
                          : ml.tier_tag === "超跌反抽"
                          ? "bg-down/15 text-down"
                          : "bg-subtle text-ink2"
                      }`}
                    >
                      {ml.rank}
                    </span>
                    <span className="truncate text-xs font-bold text-ink1">{ml.theme_name}</span>
                    <span className={`shrink-0 rounded border px-1.5 py-0.5 text-[9.5px] ${tierBadgeClass(ml.tier_tag)}`}>
                      {ml.tier_tag}
                    </span>
                    {ml.trend_pos && (
                      <span
                        className={`shrink-0 rounded px-1 py-0.5 text-[9.5px] font-medium ${
                          ml.trend_pos === "上升趋势"
                            ? "bg-up/10 text-up"
                            : ml.trend_pos === "下降通道"
                            ? "bg-down/10 text-down"
                            : "bg-subtle text-ink2"
                        }`}
                      >
                        {ml.trend_pos}
                      </span>
                    )}
                    {ml.zt_count > 0 && (
                      <span className="font-mono-num shrink-0 rounded bg-up/15 px-1 py-0.5 text-[9.5px] font-semibold text-up">
                        {ml.zt_count}涨停
                      </span>
                    )}
                  </div>
                  <div className="font-mono-num flex shrink-0 items-center gap-2 text-[11px]">
                    <span className="text-ink2">
                      净流{" "}
                      <b className={ml.main_net_yi >= 0 ? "text-up" : "text-down"}>
                        {ml.main_net_yi >= 0 ? "+" : ""}
                        {ml.main_net_yi.toFixed(1)}亿
                      </b>
                    </span>
                    <span className={`font-bold ${ml.pct_chg >= 0 ? "text-up" : "text-down"}`}>
                      {fmtPct(ml.pct_chg)}
                    </span>
                    {onJumpDiffusion && (
                      <button
                        type="button"
                        onClick={() => onJumpDiffusion(ml.theme_name)}
                        title={`查看「${ml.theme_name}」的细分扩散图谱与低位埋伏方向`}
                        className="font-sans flex items-center gap-0.5 rounded border border-gold/45 bg-gold/10 px-1.5 py-0.5 text-[10px] font-semibold text-gold transition-colors hover:bg-gold hover:text-slate-950"
                      >
                        <GitBranch className="h-2.5 w-2.5" />
                        看扩散
                      </button>
                    )}
                    {onJumpTheme && (
                      <button
                        type="button"
                        onClick={() => onJumpTheme(ml.theme_name)}
                        title={`跳转至「题材异动」锁定查看 ${ml.theme_name} 实时分时与阵型`}
                        className="font-sans flex items-center gap-0.5 rounded border border-optic/40 bg-optic/10 px-1.5 py-0.5 text-[10px] font-semibold text-optic transition-colors hover:bg-optic hover:text-slate-950"
                      >
                        板块分时
                        <ArrowUpRight className="h-2.5 w-2.5" />
                      </button>
                    )}
                  </div>
                </div>

                {/* Transparent 5D/10D Trend & Persistence Evidence Bar */}
                {ml.trend_evidence && (
                  <div className="flex flex-wrap items-center gap-x-2.5 gap-y-0.5 rounded border border-hairline bg-panel/70 px-2 py-1 text-[10px]">
                    <span className="font-mono-num text-ink2">
                      5日{" "}
                      <b className={ml.trend_evidence.cum_5d_pct >= 0 ? "text-up" : "text-down"}>
                        {fmtPct(ml.trend_evidence.cum_5d_pct)}
                      </b>
                    </span>
                    <span className="font-mono-num text-ink2">
                      10日{" "}
                      <b className={ml.trend_evidence.cum_10d_pct >= 0 ? "text-up" : "text-down"}>
                        {fmtPct(ml.trend_evidence.cum_10d_pct)}
                      </b>
                    </span>
                    <span className="font-mono-num text-ink2">
                      前9日{" "}
                      <b className={ml.trend_evidence.prior_9d_pct >= 0 ? "text-up" : "text-down"}>
                        {fmtPct(ml.trend_evidence.prior_9d_pct)}
                      </b>
                    </span>
                    <span className="font-mono-num text-ink2">
                      近5日前排 <b className="text-ink1">{ml.trend_evidence.top_days_5d}天</b>
                    </span>
                    <span className="font-mono-num text-ink2">
                      5日净流{" "}
                      <b className={ml.trend_evidence.net_5d_yi >= 0 ? "text-up" : "text-down"}>
                        {ml.trend_evidence.net_5d_yi >= 0 ? "+" : ""}
                        {ml.trend_evidence.net_5d_yi.toFixed(0)}亿
                      </b>
                    </span>
                  </div>
                )}

                {/* Real Catalyst Reason */}
                {ml.catalyst_reason && (
                  <div className="flex items-start gap-1.5 rounded bg-subtle/60 px-2 py-1 text-[10.5px] text-ink2">
                    <Sparkles className="mt-0.5 h-3 w-3 shrink-0 text-gold" />
                    <span className="line-clamp-2">
                      <b className="text-ink1">催化：</b>
                      {ml.catalyst_reason}
                    </span>
                  </div>
                )}

                {/* Structured Role Dissection Chips */}
                {ml.roles.length > 0 && (
                  <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
                    {ml.roles.map((rl) => {
                      const inPlan = sopPicks.includes(rl.symbol);
                      return (
                        <div
                          key={`${ml.theme_symbol}-${rl.symbol}`}
                          onContextMenu={(e) => {
                            e.preventDefault();
                            openStockContextMenu({ x: e.clientX, y: e.clientY, symbol: rl.symbol, name: rl.name });
                          }}
                          className="flex items-center justify-between gap-1.5 rounded-md border border-hairline bg-panel px-2 py-1.5 text-[11px] transition-colors hover:border-optic/45"
                        >
                          <div className="min-w-0">
                            <div className="flex items-center gap-1">
                              <span
                                className={`shrink-0 rounded border px-1 py-0.5 text-[9px] font-bold leading-none ${roleBadgeClass(
                                  rl.role_tone
                                )}`}
                              >
                                {rl.role}
                              </span>
                              <button
                                type="button"
                                data-preview-symbol={rl.symbol} data-stock-name={rl.name}
                                onClick={() => onSelectStock(rl.symbol, allMainlineRoleQueue)}
                                className="truncate font-bold text-ink1 hover:text-optic"
                              >
                                {rl.name}
                              </button>
                              {rl.boards >= 1 && (
                                <span className="font-mono-num shrink-0 text-[9.5px] font-bold text-up">
                                  {rl.boards}板
                                </span>
                              )}
                            </div>
                            <div className="mt-0.5 truncate text-[9.5px] text-ink2">
                              {rl.tag_note} · <span className="font-mono-num">{rl.amount_yi.toFixed(1)}亿</span>
                            </div>
                          </div>

                          <div className="flex shrink-0 items-center gap-1">
                            <span
                              className={`font-mono-num text-[11px] font-bold ${
                                rl.pct_chg >= 0 ? "text-up" : "text-down"
                              }`}
                            >
                              {fmtPct(rl.pct_chg)}
                            </span>
                            <button
                              type="button"
                              onClick={() => onAddToPlan(rl.symbol, rl.name)}
                              title={inPlan ? "已在明日计划" : "加入明日计划"}
                              className={`rounded px-1 py-0.5 text-[9.5px] font-semibold transition-colors ${
                                inPlan
                                  ? "bg-gold/15 text-gold"
                                  : "bg-optic/15 text-optic hover:bg-optic hover:text-slate-950"
                              }`}
                            >
                              {inPlan ? "已加" : "+计划"}
                            </button>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}

                {/* Veteran Battle Summary */}
                <p className="text-[10.5px] leading-relaxed text-ink2">{ml.battle_summary}</p>
              </div>
            ))
          )}
        </div>
      </div>

      {/* RIGHT 5 COLS: Space Dragon Height Battle + Yesterday High-Board Feedback + Ladder Gap */}
      <div className="flex min-h-0 flex-col overflow-hidden bg-app xl:col-span-5">
        <div className="flex items-center justify-between border-b border-hairline bg-rail px-3.5 py-1.5 text-xs">
          <span className="flex items-center gap-1.5 font-bold text-ink1">
            <Crown className="h-3.5 w-3.5 text-gold" />
            最高标生死战与接力反馈
          </span>
          <span
            className={`rounded border px-1.5 py-0.5 text-[10px] font-bold ${
              relayDifficulty === "顺风接力"
                ? "border-up/50 bg-up/15 text-up"
                : relayDifficulty === "空仓防守"
                ? "border-down/50 bg-down/15 text-down"
                : "border-gold/50 bg-gold/15 text-gold"
            }`}
          >
            {relayDifficulty}
          </span>
        </div>

        <div className="min-h-0 flex-1 space-y-3 overflow-y-auto p-3 text-xs">
          {/* 1. Ladder Gap Strip */}
          <div className="panel-card p-2.5">
            <div className="flex items-center justify-between text-[11px] font-semibold text-ink1">
              <span className="flex items-center gap-1">
                <GitCommitHorizontal className="h-3.5 w-3.5 text-optic" />
                连板梯队断层体检
              </span>
            </div>
            {ladderGaps.length > 0 && (
              <div className="mt-2 flex flex-wrap gap-1">
                {ladderGaps.map((g) => (
                  <div
                    key={g.boards}
                    className={`font-mono-num rounded border px-1.5 py-0.5 text-[10px] ${
                      g.count === 0
                        ? "border-down/50 bg-down/10 font-bold text-down"
                        : g.boards >= 4
                        ? "border-up/45 bg-up/15 font-bold text-up"
                        : "border-hairline bg-subtle text-ink1"
                    }`}
                  >
                    {g.boards}板 {g.count === 0 ? "断层" : `${g.count}家`}
                  </div>
                ))}
              </div>
            )}
            <p className="mt-1.5 text-[10.5px] leading-relaxed text-ink2">{gapAlert}</p>
          </div>

          {/* 2. Today's Space Dragons */}
          <div className="space-y-1.5">
            <div className="text-[11px] font-bold text-ink1">空间高度标杆成色</div>
            {spaceDragons.length === 0 ? (
              <div className="rounded-lg border border-dashed border-hairline py-4 text-center text-[11px] text-ink2">
                当日无连板高度标杆
              </div>
            ) : (
              spaceDragons.map((dr) => {
                const inPlan = sopPicks.includes(dr.symbol);
                return (
                  <div
                    key={dr.symbol}
                    onContextMenu={(e) => {
                      e.preventDefault();
                      openStockContextMenu({ x: e.clientX, y: e.clientY, symbol: dr.symbol, name: dr.name });
                    }}
                    className="panel-card p-2.5 transition-colors hover:border-optic/45"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex min-w-0 items-center gap-1.5">
                        <span className="font-mono-num shrink-0 rounded bg-up/20 px-1.5 py-0.5 text-[10.5px] font-extrabold text-up">
                          {dr.boards}板
                        </span>
                        <button
                          type="button"
                          data-preview-symbol={dr.symbol} data-stock-name={dr.name}
                          onClick={() => onSelectStock(dr.symbol, spaceDragonQueue)}
                          className="truncate font-bold text-ink1 hover:text-optic"
                        >
                          {dr.name}
                        </button>
                        <span className="font-mono-num text-[10px] text-ink2">{dr.code}</span>
                        <span
                          className={`shrink-0 rounded border px-1 py-0.5 text-[9.5px] font-semibold ${roleBadgeClass(
                            dr.quality_tone
                          )}`}
                        >
                          {dr.seal_quality}
                        </span>
                        {dr.meta_warn && (
                          <span className="inline-flex shrink-0 items-center gap-0.5 rounded bg-purpleWarn/15 px-1 py-0.5 text-[9.5px] font-semibold text-purpleWarn">
                            <AlertTriangle className="h-2.5 w-2.5" />
                            偏情绪
                          </span>
                        )}
                      </div>
                      <button
                        type="button"
                        onClick={() => onAddToPlan(dr.symbol, dr.name)}
                        className={`flex shrink-0 items-center gap-0.5 rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                          inPlan
                            ? "bg-gold/15 text-gold"
                            : "bg-optic/15 text-optic hover:bg-optic hover:text-slate-950"
                        }`}
                      >
                        <Plus className="h-2.5 w-2.5" />
                        {inPlan ? "已加" : "计划"}
                      </button>
                    </div>
                    <div className="font-mono-num mt-1 flex flex-wrap items-center gap-2 text-[10px] text-ink2">
                      <span>首封 {dr.first_time}</span>
                      <span>开板 {dr.open_times}次</span>
                      <span>封单 {dr.fd_amount_yi.toFixed(2)}亿</span>
                      <span>成交 {dr.amount_yi.toFixed(1)}亿</span>
                      <span className="font-sans text-ink2">{dr.industry}</span>
                    </div>
                    <p className="mt-1 text-[10.5px] leading-snug text-ink2">{dr.verdict}</p>
                  </div>
                );
              })
            )}
          </div>

          {/* 3. Yesterday >=2 Board Feedback Today */}
          <div className="space-y-1.5">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-bold text-ink1">昨日高标今日真实反馈</span>
              <span className="text-[10px] text-ink2">竞价 ➔ 收盘</span>
            </div>
            <div className="rounded-md border border-hairline bg-subtle/50 px-2.5 py-1.5 text-[10.5px] leading-snug text-ink2">
              {relayVerdict}
            </div>
            {yesterdayFeedback.length > 0 && (
              <div className="divide-y divide-hairline panel-card">
                {yesterdayFeedback.map((yf) => (
                  <div
                    key={yf.symbol}
                    onContextMenu={(e) => {
                      e.preventDefault();
                      openStockContextMenu({ x: e.clientX, y: e.clientY, symbol: yf.symbol, name: yf.name });
                    }}
                    className="flex items-center justify-between gap-2 px-2.5 py-1.5 text-[11px] hover:bg-subtle/40"
                  >
                    <div className="flex min-w-0 items-center gap-1.5">
                      <span className="font-mono-num shrink-0 rounded bg-subtle px-1 py-0.5 text-[9.5px] text-ink2">
                        昨{yf.pre_boards}板
                      </span>
                      <button
                        type="button"
                        data-preview-symbol={yf.symbol} data-stock-name={yf.name}
                        onClick={() => onSelectStock(yf.symbol, yesterdayQueue)}
                        className="truncate font-semibold text-ink1 hover:text-optic"
                      >
                        {yf.name}
                      </button>
                      {yf.hot_rank !== null && yf.hot_rank <= 50 && (
                        <span className="font-mono-num shrink-0 rounded bg-gold/15 px-1 text-[9px] text-gold">
                          人气#{yf.hot_rank}
                        </span>
                      )}
                    </div>

                    <div className="flex shrink-0 items-center gap-1.5">
                      <span className="font-mono-num text-[10px] text-ink2">
                        竞
                        <b className={yf.auc_pct >= 0 ? "text-up" : "text-down"}>
                          {yf.auc_pct >= 0 ? "+" : ""}
                          {yf.auc_pct.toFixed(1)}%
                        </b>
                      </span>
                      <span className="text-[9px] text-ink2">➔</span>
                      <span
                        className={`font-mono-num w-14 text-right font-bold ${
                          yf.close_pct >= 0 ? "text-up" : "text-down"
                        }`}
                      >
                        {fmtPct(yf.close_pct)}
                      </span>
                      <span
                        className={`w-[72px] shrink-0 rounded border px-1 py-0.5 text-center text-[9.5px] font-semibold ${roleBadgeClass(
                          yf.feedback_tone
                        )}`}
                      >
                        {yf.feedback_tag}
                      </span>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* Tomorrow Broken-Board Red-Open Rebound Watch Pool */}
          {brokenBoardWatch.length > 0 && (
            <div className="space-y-1.5">
              <div className="flex items-center justify-between text-[11px] font-bold text-ink1">
                <span className="flex items-center gap-1">
                  <Sparkles className="h-3.5 w-3.5 text-gold" />
                  明日断板红开反包观察池
                </span>
                <span className="text-[10px] font-normal text-ink2">明早 09:25 盯红开 +2%~+8.5%</span>
              </div>
              <div className="divide-y divide-hairline panel-card">
                {brokenBoardWatch.slice(0, 6).map((bw) => {
                  const inPlan = sopPicks.includes(bw.symbol);
                  return (
                    <div
                      key={bw.symbol}
                      onContextMenu={(e) => {
                        e.preventDefault();
                        openStockContextMenu({ x: e.clientX, y: e.clientY, symbol: bw.symbol, name: bw.name });
                      }}
                      className="space-y-1 px-2.5 py-1.5 text-[11px] hover:bg-subtle/40"
                    >
                      <div className="flex items-center justify-between gap-1.5">
                        <div className="flex min-w-0 items-center gap-1.5">
                          <span
                            className={`font-mono-num shrink-0 rounded px-1 py-0.5 text-[9px] font-bold ${
                              bw.watch_grade === "S"
                                ? "bg-up/20 text-up"
                                : bw.watch_grade === "A"
                                ? "bg-gold/20 text-gold"
                                : "bg-subtle text-ink2"
                            }`}
                          >
                            {bw.watch_grade}
                          </span>
                          <button
                            type="button"
                            onClick={() =>
                              onSelectStock(bw.symbol, {
                                title: "明日断板反包观察池",
                                items: brokenBoardWatch.map((x) => ({
                                  symbol: x.symbol,
                                  name: x.name,
                                  tag: x.shape_tag,
                                })),
                              })
                            }
                            className="truncate font-bold text-ink1 hover:text-optic"
                          >
                            {bw.name}
                          </button>
                          <span className="shrink-0 rounded bg-subtle px-1 py-0.5 text-[9.5px] text-ink2">
                            {bw.shape_tag}
                          </span>
                          {bw.risk_flag && (
                            <span className="shrink-0 rounded bg-down/15 px-1 py-0.5 text-[9px] font-semibold text-down">
                              {bw.risk_flag}
                            </span>
                          )}
                        </div>
                        <div className="flex shrink-0 items-center gap-1.5">
                          <span
                            className={`font-mono-num font-bold ${
                              bw.break_day_pct >= 0 ? "text-up" : "text-down"
                            }`}
                          >
                            {fmtPct(bw.break_day_pct)}
                          </span>
                          <button
                            type="button"
                            onClick={() => onAddToPlan(bw.symbol, bw.name)}
                            className={`rounded px-1.5 py-0.5 text-[9.5px] font-semibold transition-colors ${
                              inPlan
                                ? "bg-gold/15 text-gold"
                                : "bg-optic/15 text-optic hover:bg-optic hover:text-slate-950"
                            }`}
                          >
                            {inPlan ? "已加" : "+计划"}
                          </button>
                        </div>
                      </div>
                      <div className="truncate text-[10px] text-ink2">{bw.trigger_rule}</div>
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
