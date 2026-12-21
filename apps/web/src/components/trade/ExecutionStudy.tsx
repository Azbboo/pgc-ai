"use client";

import { InfoTip } from "@/components/shared/InfoTip";
import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useAuthStore } from "@/stores/useTerminalStore";
import { ApiError, request } from "@/lib/httpClient";
import { amount, changeTone, type Fill, type Journal } from "./journal";
import { executionContrast } from "./periodReport";
import css from "./TradeDesk.module.css";

type Mark = { day: string; value: number };
type Study = {
  symbol: string;
  through: string | null;
  previous: { day: string; close: number } | null;
  alternatives: { day: string; close: number | null; issue: string; benchmark: number | null }[];
  cycle: { observations: number; missing: number; unknown_fees: number; high: Mark | null; low: Mark | null };
};

export function ExecutionStudy({ fill, journal }: { fill: Fill; journal: Journal }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button className="text-optic" aria-expanded={open} onClick={() => setOpen(!open)}>
        {open ? "收起对照" : "决策对照"}
      </button>
      {open && (
        <Comparison key={journal.account + journal.revision + ":" + fill.seq} fill={fill} journal={journal} />
      )}
    </>
  );
}

function Comparison({ fill, journal }: { fill: Fill; journal: Journal }) {
  const user = useAuthStore((s) => s.authUser?.user_id);
  const token = useAuthStore((s) => s.accessToken);
  const [day, setDay] = useState("");
  const [fee, setFee] = useState("");
  const { account, revision } = journal;
  const result = useQuery({
    queryKey: ["execution-study", user, account, revision, fill.seq],
    queryFn: ({ signal }) =>
      request<Study>(
        "/user/trades/" + fill.seq + "/comparison?account=" + account + "&revision=" + revision,
        { token, signal }
      ),
    retry: false,
    staleTime: 60_000,
    enabled: !!token && !!user,
  });
  if (result.isPending) return <span role="status">核对可用收盘数据…</span>;
  if (result.isError)
    return result.error instanceof ApiError && result.error.status === 409 ? (
      <p className="text-gold">账本已变化，请刷新账本重新查看。</p>
    ) : result.error instanceof ApiError && result.error.status === 400 ? (
      <p className="text-ink2">{result.error.message}</p>
    ) : (
      <button className="desk-button" onClick={() => void result.refetch()}>
        暂时无法读取，重试
      </button>
    );
  const { previous, alternatives, cycle, through } = result.data;
  const selected =
    alternatives.find((a) => a.day === day) ?? alternatives.find((a) => !a.issue) ?? alternatives[0];
  const delta =
    selected && !selected.issue && selected.close ? executionContrast(fill, selected.close, fee) : null;
  return (
    <div className="mt-3 min-w-0 basis-full space-y-3 rounded-subtle bg-rail p-3 leading-5">
      <div className="flex items-center gap-1">
        <b>如果推迟这笔{fill.side === "buy" ? "买入" : "卖出"}到收盘</b>
        <InfoTip
          label="事后假设与盈亏口径"
          content={[
            "只对照同样股数的单笔现金差额，不改账本。收盘价是事后参考，未核实当时能否成交，不计滑点。",
            delta && "负数表示少留现金。",
            delta?.net === null && "两笔都填入有效费用才能比较净差额。",
            "本轮仍有持仓时，按可用收盘价计算累计盈亏，含分批卖出。",
            cycle.unknown_fees > 0 && `有 ${cycle.unknown_fees} 笔未填费用，暂按零估算。`,
            "仅核对已确认的交易日，最多列出成交后的 120 个交易日。缺价时保留日期，行情可能经过后续修订。",
          ].filter(Boolean).join("\n")}
        />
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="space-y-1.5">
          <b>原记录</b>
          <p className="font-mono-num">{fill.at.replace("T", " ")}</p>
          <p className="font-mono-num">
            {amount(fill.quantity, false, 0)} 股 × {amount(fill.price, false, 4)} 元
          </p>
          <p>费用　{fill.fee == null ? "未填" : amount(fill.fee) + " 元"}</p>
          <p className="text-ink2">
            {previous
              ? "此前最近记录 " + previous.day + " 收盘 " + amount(previous.close)
              : "缺少此前收盘记录"}
          </p>
          <p className="break-words">{fill.reason || "未记录成交理由"}</p>
        </div>
        <div className="min-w-0 space-y-2">
          <b>事后假设</b>
          {selected ? (
            <>
              <label className={css.field}>
                参考日和收盘价
                <PrecisionSelect
                  variant="field"
                  value={selected.day}
                  onChange={setDay}
                  options={alternatives.map((a) => [
                    a.day, `${a.day} · ${amount(a.close)}${a.issue ? " · 待核" : ""}`,
                  ] as const)}
                />
              </label>
              {selected.issue ? (
                <p className="text-gold">{selected.issue}</p>
              ) : (
                <label className={css.field}>
                  假设总费用（元）
                  <input
                    type="number"
                    step="0.01"
                    min="0"
                    value={fee}
                    onChange={(e) => setFee(e.target.value)}
                    placeholder="留空只比较价差"
                  />
                </label>
              )}
              {selected.benchmark != null && selected.day !== fill.at.slice(0, 10) && (
                <p className="text-ink2">沪深300 自原成交日收盘至参考日　{amount(selected.benchmark)}%</p>
              )}
            </>
          ) : (
            <p className="text-ink2">本笔成交后没有可对比的收盘记录。</p>
          )}
        </div>
      </div>
      {delta && (
        <div className="rounded-subtle bg-panel p-3">
          <p>
            假设比实际{delta.net != null ? "多留现金（含费用）" : "多留现金（未计费用）"}　
            <strong className={"font-mono-num " + changeTone(delta.net ?? delta.gross)}>
              {amount(delta.net ?? delta.gross)} 元
            </strong>
          </p>
        </div>
      )}
      <p className="font-mono-num text-ink2">
        {through && <>收盘资料截至 <time>{through}</time> · </>}
        有效收盘 {cycle.observations} 个 · 资料不足 {cycle.missing} 天
      </p>
      {cycle.high && cycle.low && (
        <p className="font-mono-num">
          最高 {amount(cycle.high.value)} 元（{cycle.high.day}）　最低 {amount(cycle.low.value)} 元（
          {cycle.low.day}）
        </p>
      )}
    </div>
  );
}
