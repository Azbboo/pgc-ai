"use client";

import { useEffect, useId, useRef, useState } from "react";
import Link from "next/link";
import { ArrowUpRight, CheckCircle2, X } from "lucide-react";
import * as Dialog from "@/components/shared/ControlledDialog";
import { useQuoteClock } from "@/hooks/useQuoteClock";
import { currentMark } from "@/lib/domesticQuote";
import { useSheetField } from "@/hooks/useSheetField";
import { isLocalDay } from "@/lib/decisionSource";
import { CSS_DURATION_MS } from "@/lib/motionPresets";
import { useMotionGuard } from "@/lib/useMotionGuard";
import { useAuthStore, useRealtimeTickStore, useTerminalStore } from "@/stores/useTerminalStore";
import { amount, labels, type Account, type Direction, type Plan, type Stock } from "./journal";
import { TradeComposer } from "./TradeComposer";
import { FetchingBar } from "@/components/shared/FetchingBar";
import { useTradeJournal } from "./useTradeJournal";
import { usePlans } from "./usePlans";
import css from "./QuickFillDrawer.module.css";

type Props = { open: boolean; onOpenChange: (open: boolean) => void; reviewDay?: string };

export function QuickFillDrawer(props: Props) {
  const userId = useAuthStore((s) => s.authUser?.user_id);
  const token = useAuthStore((s) => s.accessToken);
  const symbol = useTerminalStore((s) => s.activeSymbol);
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch || s.marketMode !== "CN_A");
  const [closingLock, setClosingLock] = useState(false);

  // Immediately clear on privacy, logout, account loss, or US market switch (no lingering exit shell).
  if (hidden || !userId || !token) return null;

  return (
    <Dialog.Root
      open={props.open}
      onOpenChange={(next) => {
        if (!closingLock) props.onOpenChange(next);
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-black/25" />
        <Dialog.Content
          aria-describedby={undefined}
          data-book="actual"
          className={`${css.drawer} pgc-overlay-drawer fixed inset-y-0 right-0 z-50 flex w-[min(396px,96vw)] flex-col border-l border-line-strong bg-panel text-xs text-ink1 shadow-2xl outline-none`}
        >
          {props.open ? (
            <TicketBody
              key={userId}
              initialSymbol={symbol}
              userId={userId}
              token={token}
              onBusyChange={setClosingLock}
              {...props}
            />
          ) : (
            <header className="flex h-11 shrink-0 items-center justify-between border-b border-hairline bg-rail">
              <Dialog.Title className="font-semibold">速记成交</Dialog.Title>
            </header>
          )}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

type TicketProps = Props & {
  userId: string;
  token: string;
  initialSymbol: string;
  onBusyChange: (busy: boolean) => void;
};

function TicketBody({ onOpenChange, userId, token, initialSymbol, reviewDay, onBusyChange }: TicketProps) {
  const { motionPaused } = useMotionGuard();
  const [account, setAccount] = useState<Account>("actual");
  const [chosen, setChosen] = useState<Stock>();
  const [side, setSide] = useState<Direction>("buy");
  const [savedAck, setSavedAck] = useState(false);
  const [selectedBook] = useSheetField("cn-book/", "main");
  const book = account === "actual" ? selectedBook : "main";
  const scope = useId();
  const roundRef = useRef(0);
  const confirmedSaveRef = useRef(false);
  const mountedRef = useRef(true);
  const ackTimerRef = useRef<number | null>(null);

  const symbol = chosen?.symbol ?? initialSymbol;
  const name = useTerminalStore((s) =>
    s.recentSymbols.find((x) => x.symbol === symbol)?.name?.trim() ||
    s.watchlistItems.find((x) => x.symbol === symbol)?.name?.trim() ||
    s.researchPool.find((x) => x.symbol === symbol)?.name?.trim()
  );
  const tick = useRealtimeTickStore((s) => s.liveTicks[symbol]);
  const tickName = tick && "name" in tick && typeof tick.name === "string" ? tick.name.trim() : "";
  const seed = chosen ?? { symbol, name: name || tickName || symbol.split(".")[0] };
  const reference = tick?.symbol?.toUpperCase() === symbol && tick.price > 0 && Number.isFinite(tick.price)
    ? tick.price : null;
  const now = useQuoteClock();
  const mark = reviewDay ? null : currentMark(symbol, tick, now);
  const day = tick?.trade_date && isLocalDay(tick.trade_date) ? tick.trade_date : null;
  const plans = usePlans();
  const { data, isError, isPlaceholderData: changing, refetch, pending, save, notice, setNotice } = useTradeJournal({
    userId, token, account, book, hidden: false,
  });

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      roundRef.current += 1;
      confirmedSaveRef.current = false;
      if (ackTimerRef.current !== null) {
        window.clearTimeout(ackTimerRef.current);
        ackTimerRef.current = null;
      }
      onBusyChange(false);
    };
  }, [onBusyChange]);

  useEffect(() => {
    onBusyChange(pending || savedAck);
  }, [pending, savedAck, onBusyChange]);

  function context(selected: Plan | undefined, fillPrice: (price: string) => void) {
    return (
      <div className="space-y-1.5 border-b border-hairline pb-2.5 text-ink2">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          {seed.name !== symbol.split(".")[0] && <b className="truncate text-sm text-ink1">{seed.name}</b>}
          <span className="font-mono-num tabular-nums">{symbol}</span>
          {reference != null && (
            <button
              type="button"
              title="填入参考价，请核对实际成交价"
              className="ml-auto shrink-0 rounded-subtle bg-subtle px-2 py-1 hover:text-optic"
              onClick={() => fillPrice(String(reference))}
            >
              {(mark || day) && <time className="mr-1">{mark?.stamp ?? day?.slice(5)}</time>}
              {mark ? "现价" : day ? "最新价" : "参考价"}
              <b className="font-mono-num ml-1 tabular-nums text-ink1">{amount(reference)}</b>
              <span className="ml-2 text-optic">填入</span>
            </button>
          )}
        </div>
        {plans.isError ? (
          <button type="button" className="text-gold" onClick={() => void plans.refetch()}>
            计划暂未更新，点击重试
          </button>
        ) : (
          <p className="line-clamp-2 break-words leading-5">
            {selected ? "关联计划 · " + selected.source + "　" + selected.goal : "未关联计划"}
          </p>
        )}
      </div>
    );
  }

  return (
    <div data-book={account} className="flex min-h-0 flex-1 flex-col">
      <FetchingBar active={changing} />
      <header className="flex h-11 shrink-0 items-center justify-between border-b border-hairline bg-rail">
        <Dialog.Title className="font-semibold">速记成交</Dialog.Title>
        <div role="group" aria-label="记账账户" className="flex rounded-subtle border border-hairline p-0.5">
          {(["actual", "paper"] as const).map((key) => (
            <button
              key={key}
              disabled={pending || savedAck}
              aria-pressed={account === key}
              onClick={() => {
                if (key !== account) {
                  roundRef.current += 1;
                  confirmedSaveRef.current = false;
                  setSavedAck(false);
                  setAccount(key);
                  setSide("buy");
                  setNotice("");
                }
              }}
            >
              {labels[key]}
            </button>
          ))}
        </div>
        <Link
          href="/trade"
          aria-disabled={pending || savedAck}
          className="inline-flex items-center text-ink2 hover:text-ink1"
          onClick={(event) => {
            if (pending || savedAck) event.preventDefault();
            else if (!event.metaKey && !event.ctrlKey && !event.shiftKey) onOpenChange(false);
          }}
        >
          完整账本<ArrowUpRight size={13} />
        </Link>
        <Dialog.Close aria-label="关闭速记成交" disabled={pending || savedAck} className="grid h-10 w-7 place-items-center">
          <X size={16} />
        </Dialog.Close>
      </header>
      {savedAck && (
        <div
          role="status"
          data-testid="quick-fill-saved-ack"
          className="flex items-center gap-2 border-b border-statusSuccess/35 bg-statusSuccess/10 px-4 py-2 text-xs font-semibold text-statusSuccess"
        >
          <CheckCircle2 size={15} className="shrink-0" />
          <span>已记入{labels[account]}</span>
        </div>
      )}
      {notice && <p role="alert" className="bg-gold/10 px-4 py-2 text-gold">{notice}</p>}
      {isError && (
        <button className="p-4 text-gold" onClick={() => void refetch()}>账本读取失败，点击重试</button>
      )}
      <div inert={changing || savedAck} className="desk-scroll min-h-0 flex-1 overflow-y-auto overscroll-contain">
        {!data || plans.isPending ? (
          !isError && <p role="status" className="p-4 text-ink2">正在读取账本与计划…</p>
        ) : (
          <QuickComposer
            key={[data.account, data.book_id, symbol, side].join("/")}
            quick={{ scope, reference, context }}
            reviewDay={reviewDay}
            account={data.account}
            book={data.book_id ?? "main"}
            side={side}
            setSide={setSide}
            seed={seed}
            available={Object.fromEntries(data.positions.map((row) => [row.symbol, row.quantity]))}
            plans={plans.data ?? data.plans}
            pending={pending || isError || savedAck}
            save={async (event) => {
              const round = roundRef.current;
              confirmedSaveRef.current = false;
              const ok = await save(event);
              if (!ok || !mountedRef.current || roundRef.current !== round) return false;
              confirmedSaveRef.current = true;
              const state = useTerminalStore.getState();
              if (account === "actual" && state.activeSymbol === symbol && !state.chartPlan) {
                state.setChartPlan("recent");
              }
              return true;
            }}
            hidden={false}
            pick={(row) => {
              roundRef.current += 1;
              confirmedSaveRef.current = false;
              setSavedAck(false);
              setChosen(row);
              setNotice("");
            }}
            onDone={() => {
              if (!confirmedSaveRef.current || !mountedRef.current) return;
              if (motionPaused) {
                onOpenChange(false);
                return;
              }
              const round = roundRef.current;
              setSavedAck(true);
              ackTimerRef.current = window.setTimeout(() => {
                ackTimerRef.current = null;
                if (!mountedRef.current || roundRef.current !== round) return;
                onOpenChange(false);
              }, CSS_DURATION_MS.quickFillAck);
            }}
          />
        )}
      </div>
    </div>
  );
}

// Freeze the default id while editing. A removed or revised plan must reach the composer's
// version checks, even when a background refresh reorders the list during confirmation.
function QuickComposer(props: Omit<React.ComponentProps<typeof TradeComposer>, "initialPlan">) {
  const [initialPlan] = useState(() =>
    props.plans.find((p) => p.symbol === props.seed?.symbol && p.id && p.version && p.book?.action !== "archive")?.id ?? ""
  );
  return <TradeComposer {...props} initialPlan={initialPlan} />;
}
