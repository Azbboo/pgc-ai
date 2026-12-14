import type { ApiAuctionExpectation, ApiOpeningBook } from "@pgc-ai/api-contract";
import { ChevronRight, ScanLine, ArrowUpRight } from "lucide-react";
import { fmtPct, fmtPrice } from "@/lib/formatters";

const positions = {
  defense: "不高于防守价",
  target: "已达目标价",
  inside: "在观察区间",
  above: "高于上沿",
  below: "低于下沿",
  unpriced: "待核验条件",
  waiting: "待核对",
};
const sources = {
  waiting: "09:25 后核对",
  missing: "缺同日竞价价",
  unverified: "缺量额或定格依据",
  mismatch: "撮合与开盘价不一致",
  matched: "已与开盘价核对",
  frozen: "09:25 定格",
};

function localTime(iso: string) {
  const at = Date.parse(iso);
  return Number.isFinite(at)
    ? new Date(at + 8 * 3600_000).toISOString().slice(0, 16).replace("T", " ")
    : "时间待核";
}

function Expectation({ row, inspect }: { row: ApiAuctionExpectation; inspect: (symbol: string) => void }) {
  const { main, position, price, difference_pct: diff } = row;
  const range = main.low && main.high ? fmtPrice(main.low) + " – " + fmtPrice(main.high) : null;
  return (
    <div className="rounded-[var(--subtle-radius)] bg-subtle/70 p-2.5 leading-5 text-ink2">
      <div className="flex flex-wrap items-center justify-between gap-1">
        <button
          onClick={() => inspect(row.symbol)}
          className="inline-flex items-center gap-1 font-semibold text-ink1 hover:text-optic"
        >
          {row.name} <span className="font-mono-num tabular-nums text-[10px] text-ink2">{row.symbol}</span>
          <ArrowUpRight size={13} />
        </button>
        <span className={position === "defense" ? "font-semibold text-gold" : "text-ink1"}>
          {price != null && <b className="font-mono-num tabular-nums mr-1.5">{fmtPrice(price)}</b>}
          {positions[position]}
          {diff != null && position !== "inside" && (
            <span className="font-mono-num tabular-nums ml-1">{fmtPct(diff)}</span>
          )}
        </span>
      </div>
      <div className="my-1 flex flex-wrap items-center gap-x-2">
        <span className="text-optic">{main.label}</span>
        {range && (
          <span>
            观察 <b className="font-mono-num tabular-nums">{range}</b>
          </span>
        )}
        {main.stop && (
          <span>
            防守 <b className="font-mono-num tabular-nums">{fmtPrice(main.stop)}</b>
          </span>
        )}
        {main.target && (
          <span>
            目标 <b className="font-mono-num tabular-nums">{fmtPrice(main.target)}</b>
          </span>
        )}
        <span className={price == null ? "text-gold" : ""}>{sources[row.source]}</span>
      </div>
      <details className="break-words">
        <summary className="cursor-pointer text-ink1">
          第 <span className="font-mono-num tabular-nums">{row.generation}</span> 版
          <time className="font-mono-num tabular-nums mx-1.5">{localTime(row.confirmed_at)}</time>确认 · 查看原计划
        </summary>
        <p>目标　{row.goal}</p>
        <p>条件　{main.conditions.join("，")}</p>
        <p>应对　{main.response}</p>
        <p>失效　{row.invalidation}</p>
      </details>
    </div>
  );
}

type Props = {
  book: ApiOpeningBook | null;
  error: boolean;
  loading: boolean;
  inspect: (symbol: string) => void;
};
export function AuctionExpectations({ book, error, loading, inspect }: Props) {
  if (loading || error || book?.phase === "unknown")
    return (
      <div className="mt-1 shrink-0 px-3 py-1 text-xs text-ink2" role="status">
        {loading
          ? "正在核对盘前计划…"
          : error
            ? "盘前计划暂时无法读取，刷新后重试"
            : "当日交易日历待核，暂不区分计划内外"}
      </div>
    );
  if (!book || book.phase === "closed") return null;
  if (!book.items.length)
    return (
      <p className="mt-1 shrink-0 px-3 py-1 text-[11px] text-ink2">
        <time className="font-mono-num tabular-nums">{book.day}</time> {book.phase === "before" ? "当前" : "09:15 前"}
        没有已确认的跟踪计划
      </p>
    );
  const risk = book.items.filter((item) => item.position === "defense").length;
  return (
    <details
      className="group mt-1.5 max-h-[36dvh] shrink-0 overflow-auto rounded-[var(--desk-round)] border border-hairline bg-panel text-[11px]"
      key={book.day}
    >
      <summary className="sticky top-0 z-[1] flex cursor-pointer list-none flex-wrap items-center gap-x-2 gap-y-1 bg-panel px-3 py-2 hover:bg-subtle">
        <ScanLine className="text-optic" size={15} />
        <b className="text-xs text-ink1">盘前预期</b>
        <time className="font-mono-num tabular-nums text-ink2">{book.day}</time>
        <span className="text-ink2">{book.phase === "before" ? "09:15 前可调整" : "截至 09:15"}</span>
        <span className="text-optic">
          已核价{" "}
          <b className="font-mono-num tabular-nums">
            {book.checked}/{book.items.length}
          </b>
        </span>
        {risk > 0 && <span className="text-gold">{risk} 项触及防守</span>}
        <span className="ml-auto inline-flex items-center gap-1">
          对照计划
          <ChevronRight size={14} className="transition-transform group-open:rotate-90" />
        </span>
      </summary>
      <div className="grid grid-cols-1 gap-2 px-2 pb-2 md:grid-cols-2 xl:grid-cols-3">
        {book.items.map((row) => (
          <Expectation key={row.plan_id} row={row} inspect={inspect} />
        ))}
      </div>
      <p className="px-3 pb-2 text-ink2">
        按竞价前最后确认的主情景核对，包含未上榜的股票。偏差按对应价位计算，其他条件仍需逐项确认。
      </p>
    </details>
  );
}
