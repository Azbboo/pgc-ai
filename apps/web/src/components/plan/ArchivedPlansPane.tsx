"use client";

import Link from "next/link";
import { useState } from "react";
import { ArrowLeft, ArrowUpRight, RefreshCw } from "lucide-react";
import { EmptyState } from "@/components/shared/EmptyState";
import { PlanButton } from "@/components/trade/PlanDialog";
import { amount } from "@/components/trade/journal";
import { usePlans } from "@/components/trade/usePlans";
import { formatPoolPatternLabel, formatPoolText } from "@/lib/poolLabels";
import { useTerminalStore } from "@/stores/useTerminalStore";
import css from "./Plan.module.css";

const priceOrDash = (n: number | null) => (n != null && n > 0 ? amount(n) : "—");

export function ArchivedPlansPane({
  focusPlan,
  embedded = false,
}: {
  focusPlan: string | null;
  embedded?: boolean;
}) {
  const past = usePlans(true, true);
  const openFullWatch = useTerminalStore((s) => s.openFullWatch);
  const openQuickView = useTerminalStore((s) => s.openQuickView);
  const [dismissedFocus, setDismissedFocus] = useState<string | null>(null);

  const cards = past.data ?? [];
  const activeFocus = focusPlan && focusPlan !== dismissedFocus ? focusPlan : null;
  const exact = activeFocus
    ? cards.find(
        (p) =>
          p.id === activeFocus ||
          p.id === "book:" + activeFocus ||
          p.symbol.toUpperCase() === activeFocus.toUpperCase() ||
          p.shared_entries?.some((e) => e.id === activeFocus)
      )
    : undefined;
  const visible = exact ? [exact] : cards;

  return (
    <div className={(embedded ? "h-full " : "pgc-workspace-frame panel-card ") + "flex min-h-0 flex-col bg-panel"}>
      <header className={"pgc-workspace-bar " + css.toolbar}>
        <div className={css.heading}>
          <h1>历史归档预案</h1>
          <span>核对原条件后可恢复跟踪</span>
        </div>
        <div className={css.tools}>
          <Link href="/trade?tab=plan" className="inline-flex items-center gap-1">
            <ArrowLeft size={13} />
            返回今日预案
          </Link>
          <button
            type="button"
            onClick={() => void past.refetch()}
            aria-label="刷新历史归档"
            title="刷新历史归档"
            disabled={past.isFetching}
          >
            <RefreshCw size={14} className={past.isFetching ? "animate-spin" : ""} />
          </button>
        </div>
      </header>

      <div className="desk-scroll min-h-0 flex-1 space-y-2 overflow-y-auto p-3 text-xs">
        {activeFocus && (
          <div className="flex flex-wrap items-center gap-2 rounded-subtle bg-optic/[.08] px-3 py-2">
            <span>{exact ? "已定位到归档预案 · " + exact.name : "未在历史归档中匹配到原预案"}</span>
            <button
              type="button"
              className="ml-auto text-optic hover:underline"
              onClick={() => setDismissedFocus(activeFocus)}
            >
              查看全部归档
            </button>
          </div>
        )}

        {past.isError ? (
          <div className="p-6 text-center text-ink2">
            <button type="button" className="desk-button" onClick={() => void past.refetch()}>
              归档预案读取失败，点击重试
            </button>
          </div>
        ) : past.isPending ? (
          <p role="status" className="p-6 text-center text-ink2">
            正在读取历史归档预案…
          </p>
        ) : !visible.length ? (
          <EmptyState title="还没有历史归档预案" />
        ) : (
          visible.map((item) => {
            const book = item.book;
            return (
              <article
                key={item.id}
                className="space-y-2.5 rounded-subtle border border-hairline bg-subtle/40 p-3"
              >
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    className="mr-auto flex items-center gap-1.5 font-semibold text-ink1 hover:text-optic"
                    onClick={() => openQuickView(item.symbol)}
                  >
                    <span>{item.name}</span>
                    <span className="font-mono-num text-ink2">{item.symbol}</span>
                  </button>
                  <span className="text-ink2">{formatPoolPatternLabel(item.source)}</span>
                  <span className="text-optic">{formatPoolPatternLabel(item.status)}</span>
                  <button
                    type="button"
                    className="desk-button"
                    onClick={() => openFullWatch(item.symbol, { layoutMode: "single" })}
                  >
                    看图 <ArrowUpRight size={13} />
                  </button>
                  {book ? (
                    <PlanButton plan={item} intent="history" className="desk-button !text-optic">
                      历史与恢复
                    </PlanButton>
                  ) : (
                    <PlanButton plan={item} className="desk-button !text-optic">
                      重新制定
                    </PlanButton>
                  )}
                </div>

                {item.goal && <p className="break-words leading-5 text-ink2">{formatPoolText(item.goal)}</p>}

                {book && (
                  <div className="space-y-1 rounded-subtle bg-subtle p-2.5 leading-5">
                    <div className="flex flex-wrap gap-x-4 text-ink2">
                      <span>
                        第 {book.generation} 条确认 · {book.terms.scenarios.length} 种情景
                      </span>
                      {item.quote && (
                        <span className="font-mono-num">
                          {item.quote.day} 收盘 {amount(item.quote.price)}
                        </span>
                      )}
                    </div>
                    <p className="break-words">
                      <span className="mr-2 text-gold">失效</span>
                      {book.terms.invalidation}
                    </p>
                  </div>
                )}

                <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-ink2">
                  <span>
                    观察{" "}
                    <b className="font-mono-num text-gold">
                      {priceOrDash(item.low)}
                      {item.high !== item.low && " – " + priceOrDash(item.high)}
                    </b>
                  </span>
                  <span>
                    防守 <b className="font-mono-num text-ink1">{priceOrDash(item.stop)}</b>
                  </span>
                  <span>
                    目标 <b className="font-mono-num text-ink1">{priceOrDash(item.target)}</b>
                  </span>
                </div>
              </article>
            );
          })
        )}
      </div>
    </div>
  );
}
