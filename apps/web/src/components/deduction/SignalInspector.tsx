"use client";

import Link from "next/link";
import { ArrowRight, ArrowUpRight, ChartNoAxesCombined } from "lucide-react";
import type { ApiSignalResult, ApiSignalReview } from "@pgc-ai/api-contract";
import { useRankingTactical } from "@/components/workstation/useRankingTactical";
import { fmtPct } from "@/lib/formatters";
import { validTicker } from "@/lib/routes";
import type { QuickViewQueueContext } from "@/stores/slices/navigationSlice";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { changeTone, goals, resultLabel, spread } from "./signalModel";
import { Verdict } from "./SignalDetails";
import css from "./SignalReview.module.css";

export type SignalActions = {
  historical: boolean;
  riskReady?: boolean;
  riskReason?: string;
  blockedSymbols?: ReadonlySet<string>;
  onSelectStock: (symbol: string, queue: QuickViewQueueContext) => void;
  onAddToPlan: (symbol: string, name: string) => void;
};

export function SignalInspector({
  data,
  row,
  historical,
  riskReady = true,
  riskReason = "",
  blockedSymbols,
  onSelectStock,
  onAddToPlan,
}: SignalActions & {
  data: ApiSignalReview;
  row: ApiSignalResult;
}) {
  const day = data.day;
  const origin = data.signal_day;
  const added = useTerminalStore((s) => s.sopPicks.includes(row.symbol.toUpperCase()));
  const hardBlocked = Boolean(blockedSymbols?.has(row.symbol.toUpperCase()));
  const canWrite = riskReady && !hardBlocked;
  const blockTitle = !riskReady ? (riskReason || "当日风险清单暂未就绪") : hardBlocked ? "触发当日硬风控拦截" : undefined;
  const { onTactical, pendingSymbol } = useRankingTactical(day, historical || origin !== day || !canWrite, "review", "信号推演");
  const diff = spread(row.change_pct, data.market_mean_pct);
  const pending = data.mode === "new";
  const busy = pendingSymbol === row.symbol;

  function preview() {
    if (!origin) return;
    onSelectStock(row.symbol, {
      day: origin,
      title: "信号复盘 · " + origin,
      items: (data.rows ?? []).map((item) => ({
        symbol: item.symbol, name: item.name, tag: resultLabel[item.verdict],
      })),
    });
  }

  return (
    <aside className={css.inspector} aria-label="个股信号核验" data-preview-day={origin}>
      <header>
        <div className={css.identity}>
          <h3>{row.name}</h3>
          <b>{row.symbol.split(".")[0]}</b>
          <Verdict verdict={row.verdict} />
        </div>
        <div className={css.identity}>
          <strong className={"font-mono-num " + changeTone(row.change_pct)}>
            {row.change_pct == null ? "—" : fmtPct(row.change_pct)}
          </strong>
          {diff != null && <span>较同期可比 <b className={changeTone(diff)}>{fmtPct(diff)}</b></span>}
          {pending && <span>尚待核验</span>}
        </div>
      </header>
      <div className={css.timeline}>
        <div>信号日 <time>{origin ?? "待核"}</time><ArrowRight size={12} />
          核验日 <time>{pending ? "待核" : day}</time>
        </div>
        <div>
          {data.horizon === 1 ? "短线次日" : "趋势10日"}
          <span className="font-mono-num rounded border border-hairline px-1.5">{goals[data.target]}</span>
        </div>
      </div>
      <section className={css.evidence}>
        <h4>策略来源与依据</h4>
        {row.sources.length > 0 && (
          <div className="flex flex-wrap gap-1">
            {row.sources.map((name, i) => <span key={i} className="rounded bg-subtle px-2 py-1">{name}</span>)}
          </div>
        )}
        {row.missing_day && (
          <p className={css.warning}>
            <time>{row.missing_day}</time> 起缺少连续收盘依据，未计入平均涨跌。
          </p>
        )}
        {row.reasons.length ? (
          <ul>{row.reasons.map((reason, i) => <li key={i}>{reason}</li>)}</ul>
        ) : (
          <p>{row.verdict === "missed"
            ? "当时未进入所选策略的跟踪名单。后续表现只用于核对筛选范围。"
            : "当时只留存了入选名单，缺少逐股说明。"}</p>
        )}
      </section>
      <footer>
        {!riskReady && (
          <p role="status" className="mb-1.5 text-[11px] text-ink2">
            {riskReason || "正在核验当日风险清单，暂不可加入计划或推演"}
          </p>
        )}
        <div className={css.actions}>
          <button className="bg-optic" data-preview-symbol={origin ? row.symbol : undefined} data-stock-name={row.name}
            onClick={preview} disabled={!origin}>
            <ChartNoAxesCombined size={14} />看走势
          </button>
          {canWrite && pending && data.state === "ready" && onTactical && validTicker(row.symbol, "CN_A") && (
            <button title="核对当日不复权价格后推演" disabled={busy} aria-busy={busy}
              onClick={() => onTactical(row.symbol)}>
              {busy ? "核对中…" : "战术推演"}
            </button>
          )}
          <button
            className="text-optic disabled:cursor-not-allowed"
            disabled={added || !canWrite}
            title={blockTitle}
            onClick={() => canWrite && onAddToPlan(row.symbol, row.name)}
          >
            {added ? "已加计划" : "+ 明日观察"}
          </button>
        </div>
        {origin && (
          <div className={css.links}>
            <Link href={"/?symbol=" + encodeURIComponent(row.symbol)}>
              实盘看图 <ArrowUpRight size={12} />
            </Link>
          </div>
        )}
      </footer>
    </aside>
  );
}
