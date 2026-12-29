"use client";

import Link from "next/link";
import { useState } from "react";
import { ArrowDownRight, ArrowUpRight, ChartNoAxesCombined } from "lucide-react";
import { useRankingTactical } from "@/components/workstation/useRankingTactical";
import { fmtPct, safeDiv, safeNum } from "@/lib/formatters";
import { isRealizedBigLoss, strategyExitLabel } from "@/lib/strategyOutcome";
import { validTicker } from "@/lib/routes";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { StrategyHistoryItem as Item } from "@/types/terminal";
import type { SignalActions } from "./SignalInspector";
import css from "./SignalScorecard.module.css";

function primary(item: Item) {
  const result = item.primary_pct !== undefined ? item.primary_pct : item.split_trail_ret_pct ?? item.next_close_pct;
  return item.outcome_status !== "PENDING" && item.outcome_status !== "UNBUYABLE" && Number.isFinite(result)
    ? result : null;
}

const keyOf = (item: Item) => [item.trade_date, item.strategy_id, item.symbol].join("/");
type Preview = (item: Item) => void;

function ReturnStrip({ value, scale }: { value: number; scale: number }) {
  const width = Math.min(100, safeDiv(Math.abs(value), scale) * 100);
  return (
    <span className={css.returns + " " + (value > 0 ? css.up : value < 0 ? css.down : "")}>
      <b>{fmtPct(value)}</b>
      <span className={css.track} aria-hidden><i style={{ width: width + "%" }} /></span>
    </span>
  );
}

function Highlights({ loss, ranked, preview, scale }: {
  loss?: boolean; ranked: { item: Item; value: number }[]; preview: Preview; scale: number;
}) {
  return (
    <section className={["panel-card", css.highlights, loss ? css.down : css.up].join(" ")}>
      <h3>{loss ? <ArrowDownRight size={16} /> : <ArrowUpRight size={16} />}
        {loss ? "本窗口大面复盘" : "本窗口大肉领跑"} <small>前 4 笔</small>
      </h3>
      {ranked.map(({ item, value }, i) => (
        <div key={keyOf(item)} className={css.leader} data-preview-day={item.trade_date}>
          <b>{String(i + 1).padStart(2, "0")}</b>
          <div className="min-w-0">
            <strong data-preview-symbol={item.symbol} data-stock-name={item.name}>{item.name}</strong>
            <time>{item.trade_date}</time>
            <p className="truncate" title={strategyExitLabel(item.exit_reason)}>
              {item.strategy_name}{loss && strategyExitLabel(item.exit_reason) && " · " + strategyExitLabel(item.exit_reason)}
            </p>
          </div>
          <ReturnStrip value={value} scale={scale} />
          <button onClick={() => preview(item)}>看走势</button>
        </div>
      ))}
      {!ranked.length && <p className={css.notice}>已载入信号中暂无{loss ? "大面" : "盈利"}兑现。</p>}
    </section>
  );
}

function OutcomeCard({ item, preview, onAddToPlan, onTactical, busy, scale, canWrite, blockTitle }: {
  item: Item;
  preview: Preview;
  onAddToPlan: SignalActions["onAddToPlan"];
  onTactical?: (symbol: string) => void;
  busy: boolean;
  scale: number;
  canWrite: boolean;
  blockTitle?: string;
}) {
  const added = useTerminalStore((s) => s.sopPicks.includes(item.symbol.toUpperCase()));
  const result = primary(item);
  const reason = [item.reason_brief, result !== null && strategyExitLabel(item.exit_reason)].filter(Boolean).join(" · ");
  const metrics = [
    ["次日开盘", item.next_open_pct], ["次日最高", item.next_high_pct], ["次日收盘", item.next_close_pct],
    ["3日", item.t3_close_pct], ["5日", item.t5_close_pct],
  ] as const;
  return (
    <article className={"panel-card " + css.card} data-preview-day={item.trade_date}>
      <header>
        <strong data-preview-symbol={item.symbol} data-stock-name={item.name}>{item.name}</strong>
        <b>{item.code || item.symbol.split(".")[0]}</b><time>{item.trade_date}</time>
      </header>
      <div className={css.tags}>
        <span className={css.badge}>{item.strategy_name}</span>
        {item.emotion_label && <span>{item.emotion_label}</span>}
        {isRealizedBigLoss(result) && <span className={css.down}>大面警示</span>}
      </div>
      {result === null ? <p className={css.pending}>待核验</p> : (
        <>
          <div className={css.primary}>
            {item.primary_pct != null || item.split_trail_ret_pct != null ? "平仓净收益" : "次日兑现"}
            <ReturnStrip value={result} scale={scale} />
          </div>
          <div className={css.metrics}>
            {metrics.map(([label, n]) => Number.isFinite(n) && (
              <span key={label}>{label}<b className={safeNum(n) > 0 ? css.up : safeNum(n) < 0 ? css.down : ""}>{fmtPct(n)}</b></span>
            ))}
          </div>
        </>
      )}
      <p className="truncate" title={reason}>{reason || "暂未记录入选依据"}</p>
      <footer>
        <button onClick={() => preview(item)}><ChartNoAxesCombined size={14} />看走势</button>
        <Link prefetch={false} href={"/?symbol=" + encodeURIComponent(item.symbol)}>
          实盘看图
        </Link>
        <button
          disabled={added || !canWrite}
          title={blockTitle}
          onClick={() => canWrite && onAddToPlan(item.symbol, item.name)}
        >
          {added ? "已加计划" : "+ 明日观察"}
        </button>
        {canWrite && onTactical && validTicker(item.symbol, "CN_A") && (
          <button disabled={busy} aria-busy={busy} onClick={() => onTactical(item.symbol)}>
            {busy ? "核对中…" : "推演"}
          </button>
        )}
      </footer>
    </article>
  );
}

export function SignalOutcomeShowcase({
  items,
  total,
  date,
  day,
  historical,
  riskReady = true,
  riskReason = "",
  blockedSymbols,
  clearDate,
  onSelectStock,
  onAddToPlan,
}: SignalActions & { items: Item[]; total: number; date: string; day: string; clearDate: () => void }) {
  const [limit, setLimit] = useState(24);
  const [verifiedFirst, setVerifiedFirst] = useState(true);
  const { onTactical, pendingSymbol } = useRankingTactical(day, historical || !riskReady, "review", "信号推演");
  const ranked = items.flatMap((item) => {
    const value = primary(item);
    return value == null ? [] : [{ item, value }];
  }).sort((a, b) => b.value - a.value);
  const gains = ranked.filter((r) => r.value > 0).slice(0, 4);
  const losses = ranked.filter((r) => isRealizedBigLoss(r.value)).reverse().slice(0, 4);
  const scale = Math.max(1, ...ranked.map(({ value }) => Math.abs(value)));
  const filtered = date ? items.filter((item) => item.trade_date === date) : items;
  const pending = filtered.filter((item) => primary(item) === null);
  const mixed = pending.length > 0 && pending.length < filtered.length;
  const ordered = verifiedFirst && mixed
    ? [...filtered.filter((item) => primary(item) !== null), ...pending] : filtered;
  const visible = ordered.slice(0, limit);
  function preview(item: Item) {
    const peers = items.filter((other) => other.trade_date === item.trade_date);
    onSelectStock(item.symbol, {
      day: item.trade_date, title: "策略兑现 · " + item.trade_date,
      items: peers.map((peer) => ({ symbol: peer.symbol, name: peer.name, tag: peer.strategy_name })),
    });
  }

  return (
    <>
      <div className={css.heading}>
        <h3>兑现表现</h3>
        <span>窗口共 <b>{safeNum(total)}</b> 笔 · 排名与明细取最近 <b>{items.length}</b> 笔</span>
      </div>
      <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
        <Highlights ranked={gains} scale={scale} preview={preview} />
        <Highlights ranked={losses} scale={scale} preview={preview} loss />
      </div>
      <section aria-label="信号兑现明细">
        <header className={css.heading}>
          <h3>信号日明细 <small>显示 {visible.length} / {filtered.length}</small></h3>
          {mixed && (
            <div className={css.group} role="group" aria-label="明细顺序">
              <button aria-pressed={verifiedFirst} onClick={() => setVerifiedFirst(true)}>已核验优先</button>
              <button aria-pressed={!verifiedFirst} onClick={() => setVerifiedFirst(false)}>最新信号优先</button>
            </div>
          )}
          {date && <button className={css.reset} onClick={clearDate}><time>{date}</time> 查看全窗口</button>}
        </header>
        {!riskReady && (
          <p className={css.notice} role="status">
            {riskReason || "正在核验当日风险清单，暂不可加入明日观察或推演"}
          </p>
        )}
        <div className="mt-2 grid grid-cols-1 gap-2.5 md:grid-cols-2 xl:grid-cols-3">
          {visible.map((item) => {
            const hardBlocked = Boolean(blockedSymbols?.has(item.symbol.toUpperCase()));
            const canWrite = riskReady && !hardBlocked;
            const blockTitle = !riskReady ? (riskReason || "当日风险清单暂未就绪") : hardBlocked ? "触发当日硬风控拦截" : undefined;
            return (
              <OutcomeCard
                key={keyOf(item)}
                item={item}
                scale={scale}
                preview={preview}
                onAddToPlan={onAddToPlan}
                canWrite={canWrite}
                blockTitle={blockTitle}
                busy={pendingSymbol === item.symbol}
                onTactical={canWrite && item.trade_date === day && !historical ? onTactical : undefined}
              />
            );
          })}
        </div>
        {!visible.length && (
          <p className={css.notice} role="status">{date
            ? "已载入明细中没有该信号日，可切换单一策略查看更多记录。"
            : "当前窗口没有匹配的信号，可调整窗口或兑现条件。"}</p>
        )}
        {filtered.length > limit && (
          <button className={css.more} onClick={() => setLimit(limit + 24)}>展开更多</button>
        )}
      </section>
    </>
  );
}
