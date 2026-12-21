"use client";

import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { useRef, useState } from "react";
import { Plus, X } from "lucide-react";
import { OptionTermTooltip } from "./OptionTermTooltip";
import { outcomes, resultLabels, type Draft, type Leg, type Line } from "./personalExecution";
import css from "@/components/trade/TradeDesk.module.css";

function CashFields({
  id,
  option,
  limit,
  canZero = false,
}: {
  id: number;
  option: boolean;
  limit?: number;
  canZero?: boolean;
}) {
  return (
    <>
      <label className={css.field}>
        {option ? "张数" : "股数"}
        <input
          className="font-mono-num"
          required
          name={"quantity" + id}
          type="number"
          inputMode={option ? "numeric" : "decimal"}
          min={option ? 1 : "0.000001"}
          step={option ? 1 : "0.000001"}
          max={limit ?? (option ? 1_000_000 : 100_000_000)}
        />
      </label>
      <label className={css.field}>
        {canZero ? "每股结算价" : "每股成交价"}
        <input
          className="font-mono-num"
          required
          type="number"
          inputMode="decimal"
          min={canZero ? 0 : "0.000001"}
          max="100000000"
          step="0.000001"
          name={"price" + id}
        />
      </label>
      <label className={css.field}>
        本腿总费用
        <input
          className="font-mono-num"
          required
          type="number"
          inputMode="decimal"
          min="0"
          max="100000000"
          step="0.000001"
          name={"fee" + id}
        />
      </label>
      {option && (
        <label className={css.field}>
          <span>
            <OptionTermTooltip term="IV" /> % · 选填
          </span>
          <input
            className="font-mono-num"
            type="number"
            name={"iv" + id}
            inputMode="decimal"
            min="0.0001"
            max={2000}
            step="0.0001"
          />
        </label>
      )}
    </>
  );
}

function ClosingLine({ leg }: { leg: Leg }) {
  const [picked, setPicked] = useState(false);
  const [outcome, setOutcome] = useState("trade");
  return (
    <section className="rounded-card bg-subtle/70 p-3">
      <label className="flex cursor-pointer flex-wrap items-center gap-2">
        <input
          type="checkbox"
          name={"pick" + leg.leg}
          onChange={(e) => setPicked(e.target.checked)}
          checked={picked}
        />
        <span className="font-mono-num break-all">
          {leg.occ || "正股"} · {leg.side === "long" ? "多头" : "空头"}
        </span>
        <span className="text-ink2">
          余 <b className="font-mono-num">{leg.remaining}</b> {leg.occ ? "张" : "股"}
        </span>
      </label>
      {picked && (
        <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-5">
          {leg.occ && (
            <label className={css.field}>
              退出方式
              <PrecisionSelect
                variant="field"
                name={"outcome" + leg.leg}
                value={outcome}
                aria-label="退出方式"
                onChange={setOutcome}
                options={Object.entries(outcomes).filter(
                  ([k]) => k !== (leg.side === "long" ? "assigned" : "exercise")
                )}
              />
            </label>
          )}
          <CashFields option={!!leg.occ} id={leg.leg} limit={leg.remaining} canZero={outcome !== "trade"} />
          {(outcome === "exercise" || outcome === "assigned") && (
            <p className="col-span-full text-gold">
              填实际交割折算的每股价值。这里只结算期权，正股变动请另记并核对成本，避免重复计算。
            </p>
          )}
          {outcome === "expire" && <p className="col-span-full text-gold">仅在已确认无价值到期时填写零。</p>}
        </div>
      )}
    </section>
  );
}

type Props = { draft: Draft; lines: Line[]; setLines: (v: Line[]) => void };
export function ExecutionFields({ draft, lines, setLines }: Props) {
  const serial = useRef(1);
  if (draft.kind === "void")
    return (
      <p className="rounded-subtle bg-gold/10 p-4 text-gold">
        即将撤销 {draft.label}。将重新计算关联持仓和盈亏，保留更正记录。
      </p>
    );
  if (draft.kind === "review")
    return (
      <>
        <label className={css.field}>
          原判断与结果
          <PrecisionSelect
            variant="field"
            name="result"
            defaultValue=""
            required
            aria-label="原判断与结果"
            options={[
              { value: "", disabled: true, label: "选择核验结果" },
              ...Object.entries(resultLabels),
            ]}
          />
        </label>
        <p className="rounded-subtle bg-subtle p-3 text-ink2">
          开仓事件 · {draft.group.event || "未记录"}
          <br />
          当时判断 · {draft.group.note || "未记录"}
        </p>
        <label className={css.field}>
          事件影响 · 选填
          <textarea
            name="event_impact"
            rows={3}
            maxLength={600}
            placeholder="事件发生后有哪些证据，哪些影响尚未分清？"
          />
        </label>
        <label className={css.field}>
          复盘笔记
          <textarea
            name="note"
            required
            maxLength={1000}
            rows={4}
            placeholder="记录执行差异和下次改进。此前的判断会保留。"
          />
        </label>
      </>
    );
  const opening = draft.kind === "open";
  return (
    <>
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        {opening && (
          <>
            <label className={css.field}>
              标的代码
              <input
                className="font-mono-num uppercase"
                name="symbol"
                required
                maxLength={16}
                defaultValue={draft.symbol}
              />
            </label>
            <label className={css.field}>
              交易名称
              <input name="strategy" required maxLength={48} placeholder="便于回顾同组交易" />
            </label>
          </>
        )}
        <label className={css.field + " col-span-full min-[380px]:col-span-2"}>
          成交时间 · 美东
          <input className="font-mono-num" name="at" required type="datetime-local" step={1} />
        </label>
      </div>
      {opening ? (
        <>
          {lines.map(({ key: k, option }, i) => (
            <section key={k} className="space-y-2 rounded-card bg-subtle/70 p-3">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-ink2">第 {i + 1} 腿</span>
                <div className={css.segments + " !bg-rail"}>
                  {["正股", "期权"].map((label, n) => (
                    <button
                      key={n}
                      type="button"
                      aria-pressed={option === !!n}
                      onClick={() =>
                        setLines(lines.map((row) => (row.key === k ? { ...row, option: !!n } : row)))
                      }
                    >
                      {label}
                    </button>
                  ))}
                </div>
                {lines.length > 1 && (
                  <button
                    className="desk-button ml-auto"
                    aria-label={"移除第 " + (i + 1) + " 腿"}
                    type="button"
                    onClick={() => setLines(lines.filter((l) => l.key !== k))}
                  >
                    <X size={14} />
                  </button>
                )}
              </div>
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-4" key={String(option)}>
                {option && (
                  <>
                    <label className={css.field + " col-span-2"}>
                      合约代码
                      <input
                        name={"occ" + k}
                        required
                        className="font-mono-num uppercase"
                        maxLength={32}
                        autoComplete="off"
                      />
                    </label>
                    <label className={css.field}>
                      合约乘数
                      <input
                        name={"multiplier" + k}
                        required
                        className="font-mono-num"
                        type="number"
                        min="1"
                        max="10000"
                        step="1"
                      />
                    </label>
                  </>
                )}
                <label className={css.field}>
                  开仓方向
                  <PrecisionSelect
                    variant="field"
                    name={"side" + k}
                    defaultValue=""
                    required
                    aria-label="开仓方向"
                    options={[
                      { value: "", disabled: true, label: "选择方向" },
                      ["long", "买入开仓"],
                      ["short", "卖出开仓"],
                    ]}
                  />
                </label>
                <CashFields id={k} option={option} />
              </div>
            </section>
          ))}
          {lines.length < 24 && (
            <button
              type="button"
              className={css.secondary}
              onClick={() => setLines([...lines, { key: serial.current++, option: true }])}
            >
              <Plus size={14} />
              添加一腿
            </button>
          )}
        </>
      ) : (
        <>
          <p className="text-ink2">勾选同一时刻退出的持仓，可逐腿部分平仓。</p>
          {draft.group.legs
            .filter((l) => l.remaining)
            .map((leg) => (
              <ClosingLine key={leg.leg} leg={leg} />
            ))}
        </>
      )}
      {(opening ? lines.some((l) => l.option) : draft.group.legs.some((l) => l.occ)) && (
        <label className={css.field}>
          成交时的正股价 · 与各腿隐含波动率一起用于归因，缺值可留空
          <input
            name="spot"
            type="number"
            inputMode="decimal"
            min="0.000001"
            step="0.000001"
            max="100000000"
            className="font-mono-num"
          />
        </label>
      )}
      {opening && (
        <label className={css.field}>
          关联事件 · 选填
          <input name="event" maxLength={200} placeholder="如业绩披露或产品发布" />
        </label>
      )}
      <label className={css.field}>
        {opening ? "当时判断" : "退出原因"} · 选填
        <textarea rows={2} name="note" maxLength={600} />
      </label>
    </>
  );
}
