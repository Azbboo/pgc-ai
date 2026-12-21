"use client";

import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import * as Dialog from "@radix-ui/react-dialog";
import { useQueryClient } from "@tanstack/react-query";
import type { ApiReconciliation } from "@pgc-ai/api-contract";
import { BookOpenCheck, X } from "lucide-react";
import { useRef, useState } from "react";
import { request, ApiError } from "@/lib/httpClient";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { BookCaption } from "./BookControl";
import { TradeStockField } from "./TradeStockField";
import { amount, labels, tradeTime, type Journal, type Stock } from "./journal";
import { acceptJournal } from "./journalCache";
import { kinds, statementEvent, type Draft, type Request, type Mode, type Preview } from "./statement";
import { PostingLine, StatementReview } from "./StatementReview";
import css from "./TradeDesk.module.css";

const blank: Draft = { date: "", quantity: "", previous: "", amount: "", note: "" };
const tips = {
  opening: "填入开始记账前的持仓股数和总成本。该时间需早于本组合里这只股票的首笔成交。",
  shares: "只用于总成本不变的送股、转增、拆股或并股。请按对账单填写实际变更前后的总股数。",
  cash: "分红填实收金额，补扣填实际扣款。现金按入账日单列，股数和买卖盈亏保持不变。",
};

type Props = { journal: Journal; disabled: boolean };
export function Reconcile({ journal, disabled }: Props) {
  const token = useAuthStore((s) => s.accessToken);
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const [open, setOpen] = useState(false);
  const rows = journal.adjustments ?? [];
  const paid = rows.some((x) => x.category === "cash");
  if (!token || !owner) return null;
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 pt-2 text-[11px] text-ink2">
      {paid && (
        <span>
          分红净额 <b className="font-mono-num text-ink1">{amount(journal.cash_income ?? null)}</b> 元
        </span>
      )}
      {!rows.length && <span>期初持仓、送转和分红</span>}
      <Dialog.Root open={open} onOpenChange={setOpen}>
        <Dialog.Trigger
          type="button"
          className="desk-button ml-auto gap-1 !text-optic"
          aria-label="持仓对账"
          disabled={disabled}
        >
          <BookOpenCheck size={15} />
          持仓对账{rows.length ? " · " + rows.length : ""}
        </Dialog.Trigger>
        {open && (
          <StatementEditor
            key={owner}
            journal={journal}
            owner={owner}
            token={token}
            close={() => setOpen(false)}
          />
        )}
      </Dialog.Root>
    </div>
  );
}

function StatementEditor({
  journal,
  owner,
  token,
  close,
}: {
  journal: Journal;
  owner: string;
  token: string;
  close: () => void;
}) {
  const { account, revision } = journal;
  const book = journal.book_id ?? "main";
  const entries = journal.adjustments ?? [];
  const [mode, setMode] = useState<Mode>(() =>
    entries.length ? "history" : journal.positions.length ? "shares" : "opening"
  );
  const [fields, setFields] = useState<Draft>(blank);
  const [search, setSearch] = useState("");
  const [deduct, setDeduct] = useState(false);
  const [review, setReview] = useState<Request | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const cache = useQueryClient();
  const scroll = useRef<HTMLDivElement>(null);
  const reversing = review?.body.event.category === "cancel";
  const expired = !!review && review.body.revision !== revision;
  const active = journal.positions.find((p) => p.symbol === fields.stock?.symbol);

  function update(part: Partial<Draft>) {
    setFields({ ...fields, ...part });
    setError("");
  }
  function stock(value: Stock) {
    setSearch("");
    update({ stock: { name: value.name, symbol: value.symbol } });
  }
  function clear(next: Mode) {
    setMode(next);
    setReview(null);
    setError("");
    setSearch("");
    setDeduct(false);
    setFields(blank);
  }
  async function send(body: ApiReconciliation) {
    if (busy || useAuthStore.getState().authUser?.user_id !== owner) return;
    setBusy(true);
    setError("");
    try {
      const result = await request<Preview>("/user/trades/reconcile", {
        token,
        method: "POST",
        body: JSON.stringify(body),
      });
      if (useAuthStore.getState().authUser?.user_id !== owner) return;
      if (result.committed && result.journal) {
        if (!(await acceptJournal(cache, owner, result.journal))) return;
        useTerminalStore
          .getState()
          .pushToast({ tone: "success", title: reversing ? "已撤销对账记录，持仓已重算" : "已保存对账记录" });
        close();
      } else if (body.action === "preview") {
        setReview({ info: result, body });
        scroll.current?.scrollTo(0, 0);
      }
    } catch (err) {
      const code = err instanceof ApiError ? err.status : 0;
      if (body.action === "commit" || code === 409) {
        setReview(null);
        await cache.invalidateQueries({ queryKey: ["trade-journal", owner, account] });
      }
      setError(
        code === 409
          ? "账本有变动，请重新预览。"
          : err instanceof ApiError && code === 400
            ? err.message
            : code === 422
              ? "请核对入账时间、股数和金额。"
              : body.action === "commit"
                ? "未能确认保存结果，请先核对最新记录。"
                : "无法读取预览，请稍后重试。"
      );
    } finally {
      setBusy(false);
    }
  }

  function submit() {
    if (review) {
      if (!expired)
        void send({ ...review.body, action: "commit", confirmed: true, receipt: review.info.receipt });
      return;
    }
    if (mode === "history") return;
    if (search.trim()) return setError("请先选择搜索结果。");
    const cash = mode === "cash";
    if (cash && fields.amount.trim().startsWith("-")) return setError("请选择补扣，金额填写正数。");
    const event = statementEvent(
      mode,
      cash && deduct ? { ...fields, amount: "-" + fields.amount.trim() } : fields
    );
    if (typeof event === "string") return setError(event);
    void send({ action: "preview", account, book_id: book, revision, event });
  }

  return (
    <Dialog.Portal>
      <Dialog.Overlay className="fixed inset-0 z-[120] bg-black/55" />
      <Dialog.Content
        className="pgc-pop-in fixed left-1/2 top-1/2 z-[121] flex max-h-[94dvh] w-[min(520px,96vw)] -translate-x-1/2 -translate-y-1/2 flex-col rounded-card bg-panel text-xs leading-5 text-ink1 shadow-2xl"
        onPointerDownOutside={(e) => e.preventDefault()}
        onEscapeKeyDown={(e) => {
          if (busy) e.preventDefault();
        }}
      >
        <header className="flex items-start justify-between gap-2 p-4 pb-2">
          <div>
            <Dialog.Title className="text-[15px] font-semibold">
              {review ? "核对持仓变化" : "持仓对账"} · {labels[account]}
            </Dialog.Title>
            <Dialog.Description asChild>
              <div className="mt-1 text-ink2">
                {account === "actual" ? <BookCaption market="CN_A" id={book} /> : "仅调整当前模拟组合"}
              </div>
            </Dialog.Description>
          </div>
          <Dialog.Close disabled={busy} aria-label="关闭对账" className="desk-button">
            <X size={16} />
          </Dialog.Close>
        </header>
        <div ref={scroll} className="desk-scroll min-h-0 overflow-y-auto px-4 pb-2">
          {review ? (
            <StatementReview value={review.info} reversing={reversing} />
          ) : (
            <fieldset className="min-w-0 space-y-3" disabled={busy}>
              <div
                className="grid grid-cols-2 gap-1 min-[450px]:grid-cols-4"
                role="group"
                aria-label="对账类型"
              >
                {(Object.keys(kinds) as Mode[]).map((k) => (
                  <button
                    key={k}
                    type="button"
                    className="min-h-8 rounded-subtle bg-subtle px-2 text-ink2 aria-pressed:bg-optic/15 aria-pressed:text-optic max-sm:min-h-10"
                    aria-pressed={mode === k}
                    onClick={() => {
                      if (mode !== k) clear(k);
                    }}
                  >
                    {kinds[k]}
                  </button>
                ))}
              </div>
              {mode === "history" ? (
                <>
                  {!entries.length && <p className="p-5 text-center text-ink2">本组合还没有对账记录。</p>}
                  {entries
                    .slice()
                    .reverse()
                    .map((item) => (
                      <div className="flex items-center gap-1 rounded-subtle bg-subtle p-3" key={item.seq}>
                        <PostingLine item={item} />
                        <button
                          type="button"
                          className="desk-button"
                          onClick={() =>
                            void send({
                              action: "preview",
                              account,
                              book_id: book,
                              revision,
                              event: { category: "cancel", seq: item.seq },
                            })
                          }
                        >
                          撤销
                        </button>
                      </div>
                    ))}
                </>
              ) : (
                <>
                  <p className="text-ink2">{tips[mode]}</p>
                  {mode === "opening" ? (
                    <TradeStockField seed={fields.stock} value={search} change={setSearch} pick={stock} />
                  ) : (
                    <HeldStock
                      journal={journal}
                      includeClosed={mode === "cash"}
                      value={fields.stock}
                      pick={stock}
                    />
                  )}
                  {active && (
                    <p className="font-mono-num !mt-1 text-ink2">
                      当前记录　{amount(active.quantity, false, 0)} 股 · 总成本 {amount(active.cost)} 元
                    </p>
                  )}
                  <label className={css.field}>
                    入账时间（北京时间）
                    <input
                      type="datetime-local"
                      max={tradeTime()}
                      value={fields.date}
                      onChange={(e) => update({ date: e.target.value })}
                    />
                  </label>
                  {mode === "cash" && (
                    <div className={css.segments + " w-fit"}>
                      <button type="button" aria-pressed={!deduct} onClick={() => setDeduct(false)}>
                        分红入账
                      </button>
                      <button type="button" aria-pressed={deduct} onClick={() => setDeduct(true)}>
                        补扣
                      </button>
                    </div>
                  )}
                  <div className={"grid gap-3 " + (mode === "cash" ? "grid-cols-1" : "grid-cols-2")}>
                    {mode === "shares" && (
                      <label className={css.field}>
                        调整前股数
                        <input
                          inputMode="numeric"
                          value={fields.previous}
                          onChange={(e) => update({ previous: e.target.value })}
                        />
                      </label>
                    )}
                    {mode !== "cash" && (
                      <label className={css.field}>
                        {mode === "shares" ? "调整后股数" : "期初股数"}
                        <input
                          inputMode="numeric"
                          value={fields.quantity}
                          onChange={(e) => update({ quantity: e.target.value })}
                        />
                      </label>
                    )}
                    {mode !== "shares" && (
                      <label className={css.field}>
                        {mode === "opening" ? "总成本（元）" : deduct ? "补扣金额（元）" : "实收金额（元）"}
                        <input
                          inputMode="decimal"
                          value={fields.amount}
                          onChange={(e) => update({ amount: e.target.value })}
                        />
                      </label>
                    )}
                  </div>
                  <label className={css.field}>
                    对账备注
                    <input
                      maxLength={240}
                      value={fields.note}
                      placeholder="选填，请勿填写账户号码"
                      onChange={(e) => update({ note: e.target.value })}
                    />
                  </label>
                </>
              )}
            </fieldset>
          )}
        </div>
        <div className="space-y-2 p-4 pt-2">
          {(error || expired) && (
            <p role="alert" className="text-gold">
              {expired ? "账本已变化，请返回重新核对。" : error}
            </p>
          )}
          <div className="flex items-center gap-2">
            {review ? (
              <button
                className={css.secondary}
                disabled={busy}
                onClick={() => {
                  setReview(null);
                  setError("");
                }}
              >
                {reversing ? "返回记录" : "返回修改"}
              </button>
            ) : (
              <Dialog.Close className={css.secondary} disabled={busy}>
                关闭
              </Dialog.Close>
            )}
            {(mode !== "history" || review) && (
              <button className={css.primary} disabled={busy || expired} onClick={submit}>
                {busy ? "正在核对…" : !review ? "预览变化" : reversing ? "确认撤销" : "确认对账"}
              </button>
            )}
          </div>
        </div>
      </Dialog.Content>
    </Dialog.Portal>
  );
}

function HeldStock({
  journal,
  includeClosed,
  value,
  pick,
}: {
  journal: Journal;
  includeClosed: boolean;
  value?: Stock;
  pick: (v: Stock) => void;
}) {
  const known = new Map<string, Stock>();
  for (const stock of [...journal.positions, ...journal.fills])
    if (!known.has(stock.symbol)) known.set(stock.symbol, stock);
  return (
    <label className={css.field}>
      选择股票
      <PrecisionSelect
        variant="field"
        value={value?.symbol ?? ""}
        aria-label="选择股票"
        onChange={(nextValue) => {
          const item = known.get(nextValue);
          if (item) pick(item);
        }}
        options={[
          { value: "", disabled: true, label: known.size ? "选择要对账的股票" : "请先记入期初持仓或买入成交" },
          ...[...known.values()].map((s) => [s.symbol, `${s.name} · ${s.symbol.slice(0, 6)}`] as const),
        ]}
      />
      {includeClosed && <span className="text-[11px] text-ink2">可选择已卖出的股票。</span>}
    </label>
  );
}
