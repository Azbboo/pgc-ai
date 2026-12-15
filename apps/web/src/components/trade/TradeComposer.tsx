"use client";

import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { formatPoolPatternLabel, formatPoolText } from "@/lib/poolLabels";
import { useSheetField } from "@/hooks/useSheetField";

import { useEffect, useRef, useState } from "react";
import { Check, CircleAlert, Plus, ReceiptText } from "lucide-react";
import { TradeStockField } from "./TradeStockField";
import {
  amount,
  labels,
  tradeTime,
  type Account,
  type Direction,
  type NewFill,
  type Plan,
  type Save,
  type Stock,
} from "./journal";
import { BookCaption } from "./BookControl";
import css from "./TradeDesk.module.css";

export function TradeComposer({
  account,
  book,
  reviewDay,
  quick,
  side,
  setSide,
  seed,
  plans,
  initialPlan,
  save,
  pending,
  available,
  pick,
  hidden,
  onDone,
}: {
  account: Account;
  book?: string;
  reviewDay?: string;
  quick?: {
    scope: string;
    reference: number | null;
    context: (selected: Plan | undefined, fillPrice: (price: string) => void) => React.ReactNode;
  };
  side: Direction;
  setSide: (next: Direction) => void;
  seed?: Stock;
  initialPlan: string;
  plans: Plan[];
  save: Save;
  pending: boolean;
  available: Record<string, number>;
  pick: (stock: Stock) => void;
  hidden: boolean;
  onDone: () => void;
}) {
  const draft = [quick?.scope ?? "cn-fill", account, book, seed?.symbol ?? "", initialPlan, side].join("/");
  const [initialTime] = useState(() => quick ? tradeTime() : "");
  const [at, setAt] = useSheetField(draft + "/at", initialTime);
  const [price, setPrice] = useSheetField(draft + "/price", "");
  const [quantity, setQuantity] = useSheetField(draft + "/quantity", "");
  const [fee, setFee] = useSheetField(draft + "/fee", "");
  const [reason, setReason] = useSheetField(draft + "/reason", "");
  const [search, setSearch] = useState("");
  const checkTitle = useRef<HTMLHeadingElement>(null);
  const [plan, setPlan] = useSheetField(draft + "/plan", initialPlan);
  const [confirming, setConfirming] = useState(false);
  const [confirmedVersion, setConfirmedVersion] = useState("");
  const [error, setError] = useState("");
  useEffect(() => {
    if (confirming) checkTitle.current?.focus();
  }, [confirming]);
  const linked = seed ? plans.filter((p) => p.symbol === seed.symbol) : [];
  const selected = linked.find((p) => p.id === plan);
  const maximum = seed ? (available[seed.symbol] ?? 0) : 0;
  const qty = Number(quantity);
  const value = Number(price);
  const total = value * qty + (side === "buy" ? 1 : -1) * Number(fee);
  const isBuy = side === "buy";
  const readyForDetails = !!seed && !search.trim();

  async function submit() {
    setError("");
    if (pending || hidden) return;
    if (!seed || !readyForDetails) return setError("请从搜索结果选择一只股票");
    if (!(value > 0) || !Number.isFinite(value)) return setError("请核对成交价格");
    if (fee.trim() && (!Number.isFinite(Number(fee)) || Number(fee) < 0)) return setError("请核对成交费用");
    if (!Number.isSafeInteger(qty) || qty < 1) return setError("成交数量应为正整数");
    if (!isBuy && qty > maximum) return setError("卖出数量超过该账户的在持数量");
    if (!at || at > tradeTime()) return setError("请选择已发生的成交时间");
    if (plan && !selected) {
      setConfirming(false);
      return setError("原预案已失效，请重新选择或取消关联。");
    }
    if (confirming && (selected?.version ?? "") !== confirmedVersion) {
      setConfirming(false);
      return setError("预案有更新，请重新核对成交。");
    }
    if (!confirming) {
      setConfirmedVersion(selected?.version ?? "");
      setConfirming(true);
      return;
    }
    const entry: NewFill = {
      kind: "fill",
      symbol: seed.symbol,
      name: seed.name,
      at,
      side,
      price: value,
      quantity: qty,
      fee: fee.trim() ? Number(fee) : null,
      reason: reason.trim(),
      plan: selected ? selected.id : "",
      plan_version: selected?.version,
    };
    if (await save(entry)) {
      setPrice("");
      setQuantity("");
      setFee("");
      setReason("");
      setAt("");
      setPlan(initialPlan);
      setConfirming(false);
      setSide("buy");
      onDone();
    } else {
      setConfirming(false);
    }
  }
  return (
    <form
      className={css.composer}
      onSubmit={(e) => {
        e.preventDefault();
        void submit();
      }}
    >
      {quick && !confirming ? quick.context(selected, setPrice) : (
        <div className="flex items-center justify-between border-b border-hairline pb-2.5">
          <h2
            ref={checkTitle}
            tabIndex={-1}
            className="flex items-center gap-2 text-sm font-semibold outline-none"
          >
            <ReceiptText className="text-[rgb(var(--book-color))]" size={16} />
            {confirming ? "核对成交" : "记一笔"}
          </h2>
          <span
            className={`rounded-[4px] border px-1.5 py-0.5 text-[11px] font-medium ${
              account === "paper" ? "border-gold/40 bg-gold/10 text-gold" : "border-optic/35 bg-optic/10 text-optic"
            }`}
          >
            {labels[account]}
          </span>
        </div>
      )}
      {hidden ? (
        <p className="py-6 text-center text-ink2">已隐藏账户信息，关闭隐私模式后可记账。</p>
      ) : (
        <>
          {confirming && seed ? (
            <div className="space-y-3 rounded-[var(--subtle-radius)] border border-hairline bg-rail p-4">
              <b className="text-sm">
                {seed.name} · <span className={isBuy ? "text-up" : "text-down"}>{isBuy ? "买入" : "卖出"}</span>
              </b>
              {account === "actual" && <BookCaption market="CN_A" id={book} />}
              <div className="font-mono-num text-ink2">
                {seed.symbol} · {at.replace("T", " ")}
              </div>
              <div className="font-mono-num text-base">
                {price} 元 × {qty} 股
              </div>
              <p>
                费用 <span className="font-mono-num">{fee || "未填写"}</span>
                {fee ? " 元" : ""}
              </p>
              <p>关联预案　{selected ? formatPoolPatternLabel(selected.source) : plan ? "原预案已失效" : "未关联"}</p>
              {selected && (
                <div className="rounded-md bg-subtle p-2 text-[11px] leading-5 text-ink2">
                  <p className="break-words">{formatPoolText(selected.goal)}</p>
                  <p className="font-mono-num">
                    观察 {amount(selected.low)}
                    {selected.low !== selected.high && " – " + amount(selected.high)}
                  </p>
                  <p className="font-mono-num">
                    防守 {amount(selected.stop)}　目标 {amount(selected.target)}
                  </p>
                  <p>补录成交请核对预案版本。</p>
                </div>
              )}
              {reason && <p className="break-words text-ink2">{reason}</p>}
            </div>
          ) : (
            <>
              <div className={css.segments} data-side={side} aria-label="成交方向" role="group">
                {(["buy", "sell"] as const).map((d) => (
                  <button
                    type="button"
                    key={d}
                    className="flex-1"
                    aria-pressed={side === d}
                    onClick={() => {
                      setSide(d);
                      setError("");
                    }}
                  >
                    {d === "buy" ? "买入" : "卖出"}
                  </button>
                ))}
              </div>
              {reviewDay && (
                <p className="text-xs leading-5 text-ink2">
                  复盘日期 <time className="font-mono-num">{reviewDay}</time>，请填写实际成交时间。
                </p>
              )}
              <TradeStockField
                seed={seed}
                value={search}
                change={setSearch}
                pick={(row) => {
                  setError("");
                  pick(row);
                }}
              />
              <fieldset className={css.fillDetails} aria-label="成交资料" disabled={!readyForDetails}>
                <label className={css.field}>
                  成交时间（北京时间）
                  <input
                    required
                    className="font-mono-num"
                    type="datetime-local"
                    value={at}
                    onChange={(e) => setAt(e.target.value)}
                  />
                </label>
                {reviewDay && at && at.slice(0, 10) !== reviewDay && (
                  <p className="text-xs text-gold">
                    成交日期与复盘日期不同，将计入 <time>{at.slice(0, 10)}</time>。
                  </p>
                )}
                <div className="grid grid-cols-2 gap-3">
                  <label className={css.field}>
                    成交价（元）
                    <input
                      className="font-mono-num"
                      type="number"
                      min="0.0001"
                      step="0.0001"
                      max="999999"
                      required
                      inputMode="decimal"
                      value={price}
                      onChange={(e) => setPrice(e.target.value)}
                      placeholder={quick?.reference ? "参考 " + quick.reference : "手动输入"}
                    />
                  </label>
                  <label className={css.field}>
                    数量（股）
                    <input
                      className="font-mono-num"
                      type="number"
                      min={1}
                      max={999999999}
                      step={1}
                      required
                      inputMode="numeric"
                      value={quantity}
                      onChange={(e) => setQuantity(e.target.value)}
                      placeholder="手动输入"
                    />
                  </label>
                </div>
                {seed && !isBuy && (
                  <div className="-mt-2 flex justify-between text-ink2">
                    当前已记录持股<span className="font-mono-num">{amount(maximum, false, 0)} 股</span>
                  </div>
                )}
                <label className={css.field}>
                  本笔费用（元）
                  <input
                    className="font-mono-num"
                    type="number"
                    min={0}
                    max={9999999}
                    step={0.01}
                    inputMode="decimal"
                    placeholder="可选，未填按 0 估算"
                    value={fee}
                    onChange={(e) => setFee(e.target.value)}
                  />
                </label>
                {(!!linked.length || !!plan) && (
                  <label className={css.field}>
                    关联交易预案
                    <PrecisionSelect
                      variant="field"
                      value={plan}
                      onChange={setPlan}
                      options={[
                        ["", "不关联"],
                        ...(plan && !selected ? [{ value: plan, label: "原预案已失效", disabled: true }] : []),
                        ...linked.map((x) => [
                          x.id, `${formatPoolPatternLabel(x.source)} · ${formatPoolPatternLabel(x.status)}`,
                        ] as const),
                      ]}
                    />
                  </label>
                )}
                <label className={css.field}>
                  操作理由
                  <textarea
                    maxLength={500}
                    rows={2}
                    placeholder="可选，记录当时的想法"
                    value={reason}
                    onChange={(e) => setReason(e.target.value)}
                  />
                </label>
              </fieldset>
            </>
          )}
          <div className={css.estimate}>
            <span>{isBuy ? "预计支出" : "预计收回"}</span>
            <b className="font-mono-num text-base font-semibold text-ink1">
              {readyForDetails && price && quantity && Number.isFinite(total) ? amount(total) + " 元" : "—"}
            </b>
          </div>
          {error && (
            <p role="alert" className="flex items-center gap-2 text-gold">
              <CircleAlert size={14} />
              {error}
            </p>
          )}
          <div className="flex gap-2">
            {confirming && (
              <button
                type="button"
                className={css.secondary}
                disabled={pending}
                onClick={() => setConfirming(false)}
              >
                返回修改
              </button>
            )}
            <button type="submit" disabled={pending || !readyForDetails} className={css.primary}>
              {confirming ? <Check size={15} /> : <Plus size={15} />}
              {pending
                ? "保存中…"
                : confirming
                  ? account === "actual"
                    ? "确认真实成交"
                    : "确认模拟记录"
                  : readyForDetails
                    ? "核对并记账"
                    : "请先选择股票"}
            </button>
          </div>
          <p className="text-[11px] leading-5 text-ink2">
            {account === "actual"
              ? "仅记账，不下单。"
              : "模拟记录单独统计。"}
          </p>
        </>
      )}
    </form>
  );
}
