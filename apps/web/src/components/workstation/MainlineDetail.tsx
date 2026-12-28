"use client";

import Link from "next/link";
import { ArrowUpRight, ChevronRight, Sparkles } from "lucide-react";
import type { SectorCoreLeader, SectorResonanceItem as Sector } from "@/lib/sectorResonanceApi";
import { fmtPct } from "@/lib/formatters";
import type { MainlineFocus } from "@/stores/mainline";
import { activeMainline } from "@/stores/mainline";
import { useTerminalStore, useRealtimeTickStore } from "@/stores/useTerminalStore";
import { detailHref } from "@/components/theme/decisionFacts";
import { BoardLabel, QuoteRow } from "./QuoteList";
import {
  eligibleLeaders,
  follow,
  lineQuote,
  lineResearch,
  mainlineQuestion,
  positionLink,
  type PersonalMatch,
} from "./mainlineModel";
import styles from "./Mainline.module.css";

type Props = {
  sector: Sector;
  members?: string[];
  today: string;
  focus: MainlineFocus | null;
  match?: PersonalMatch;
  unavailable?: boolean;
  loading?: boolean;
};

function Leader({
  stock,
  sector,
  today,
  match,
}: Pick<Props, "sector" | "today" | "match"> & { stock: SectorCoreLeader }) {
  const select = useTerminalStore((s) => s.focusMainline);
  const tick = useRealtimeTickStore((s) => s.liveTicks[stock.symbol]);
  const quote = lineQuote(stock, sector.trade_date, today, tick);
  const holding = match?.positions.some((p) => p.symbol === stock.symbol);
  const planned = match?.plans.some((p) => p.symbol === stock.symbol);
  return (
    <QuoteRow
      {...quote}
      symbol={stock.symbol}
      name={stock.name}
      onSelect={() => select(follow(sector, stock))}
      title={sector.sector_name + " · " + stock.name + " · " + sector.trade_date}
      badge={<BoardLabel boards={stock.boards} />}
    >
      <span className="font-mono-num">{stock.code}</span>
      {holding && <span className="text-gold">持有</span>}
      {planned && <span className="text-optic">有计划</span>}
      {quote.tick && <span>盘中</span>}
      <span className="truncate">{stock.industry}</span>
    </QuoteRow>
  );
}

function Inventory({ sector, match }: { sector: Sector; match: PersonalMatch }) {
  const select = useTerminalStore((s) => s.focusMainline);
  if (!match.positions.length && !match.plans.length) return null;
  return (
    <div className={styles.personal}>
      <div className="flex flex-wrap items-center gap-x-2">
        <b className="text-ink1">当前持有 {match.positions.length} 只</b>
        {!!match.positions.length && match.costPct != null && (
          <span className="font-mono-num" title="占本人各实盘组合已记持仓总成本的比例">
            占成本 {fmtPct(match.costPct, 1, false)}
          </span>
        )}
        <span>计划 {match.plans.length} 份</span>
      </div>
      {match.positions.map((p) => (
        <div className={styles.match} key={p.symbol}>
          <button onClick={() => select(follow(sector, p))}>{p.name}</button>
          {match.books.get(p.symbol)?.map((book, i, books) => (
            <Link href={positionLink(p.symbol, book)} key={book}>
              {books.length > 1 ? "持仓 " + (i + 1) : "看持仓"} <ArrowUpRight size={12} />
            </Link>
          ))}
        </div>
      ))}
      {match.plans.map((plan) => (
        <div key={plan.id} className={styles.match}>
          <button onClick={() => select(follow(sector, plan))}>{plan.name}</button>
          <Link href={"/trade?tab=plan&focusPlan=" + encodeURIComponent(plan.id)} title={plan.goal}>
            <span className="truncate">{plan.source}</span> <ArrowUpRight size={12} />
          </Link>
        </div>
      ))}
    </div>
  );
}

export function MainlineDetail({ sector, members, today, focus, match, unavailable, loading }: Props) {
  const leaders = eligibleLeaders(sector, members);
  const select = useTerminalStore((s) => s.focusMainline);
  return (
    <div className={styles.detail}>
      <p className="break-words px-2 text-ink2">
        {(sector.consecutive_days ?? 0) >= 21 ? sector.reason_brief : "连续样本不足 21 日，仅供观察。"}
      </p>
      <div className="mt-1 flex flex-wrap gap-x-2 px-2 text-ink2">
        <span>
          {sector.member_date ? (
            <>
              成分 <time>{sector.member_date}</time>
            </>
          ) : (
            "按当日行业名录"
          )}
        </span>
        <span>
          已覆盖{" "}
          <b className="font-mono-num font-normal">
            {sector.member_count}/{sector.member_total ?? members?.length ?? "—"}
          </b>{" "}
          只
        </span>
      </div>
      {unavailable && <p className="px-2 py-1 text-gold">持仓和计划暂时无法核对</p>}
      {loading && <p className="px-2 py-1 text-ink2">正在核对持仓与计划…</p>}
      {match && <Inventory match={match} sector={sector} />}
      <div className="flex flex-wrap items-center justify-between gap-1 px-2 pb-1 pt-2.5 text-ink2">
        <span>活跃股</span>
        <Link
          className="inline-flex items-center gap-1 text-optic"
          href={detailHref(sector.level, sector.sector_code, sector.trade_date)}
        >
          走势与成分股 <ChevronRight size={12} />
        </Link>
      </div>
      {leaders.length ? (
        leaders.map((stock) => (
          <Leader key={stock.symbol} stock={stock} sector={sector} today={today} match={match} />
        ))
      ) : (
        <p className="px-2 py-2 text-ink2">没有同日有效个股报价</p>
      )}
      {focus && (
        <div className={styles.links}>
          <Link href={lineResearch(focus)}>
            {focus.stock}研究 <ArrowUpRight size={13} />
          </Link>
          <button onClick={() => select(focus, "assistant")}>
            <Sparkles size={12} />
            副驾驶
          </button>
        </div>
      )}
    </div>
  );
}

export function MainlineAssistant({ symbol, busy }: { symbol: string; busy: boolean }) {
  const f = useTerminalStore(activeMainline);
  const pinned = useTerminalStore((s) => s.lockedCopilotSymbol);
  const prompt = useTerminalStore((s) => s.pendingAgentQuestion);
  if (!f || prompt) return null;
  if (pinned && symbol !== f.symbol)
    return (
      <div className={styles.bridge}>
        <span>
          副驾驶已锁定 <b className="font-mono-num">{symbol.slice(0, 6)}</b>
        </span>
        <button disabled={busy} onClick={() => useTerminalStore.setState({ lockedCopilotSymbol: null })}>
          跟随{f.stock}
        </button>
      </div>
    );
  if (symbol !== f.symbol) return null;
  return (
    <div className={styles.bridge}>
      <Link href={lineResearch(f)} title={f.name + " · " + f.stock + " · " + f.day}>
        <b>
          {f.name} · {f.stock}
        </b>
        <span>
          <time>{f.day}</time>　红盘 {fmtPct(f.red, 0, false)}　{f.phase}
        </span>
      </Link>
      <button
        disabled={busy}
        title="先核对问题，再发送"
        onClick={() => {
          useTerminalStore.setState({
            pendingAgentQuestion: mainlineQuestion(f),
            questionSymbol: f.symbol,
            questionContextDay: null,
          });
        }}
      >
        对照主线
      </button>
    </div>
  );
}
