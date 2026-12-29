"use client";

import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { Activity, ChevronRight, X } from "lucide-react";
import Link from "next/link";
import { fmtPct } from "@/lib/formatters";
import { replayStock } from "@/components/theme/discoveryRoute";
import type { StrategyArenaSummaryItem, StrategyTracking } from "@/types/terminal";

function Change({ value }: { value: number | null }) {
  return (
    <b className={"font-mono-num tabular-nums " + (!value ? "text-ink1" : value > 0 ? "text-up" : "text-down")}>
      {value == null ? "—" : fmtPct(value)}
    </b>
  );
}

function Outcomes({ data }: { data: StrategyTracking }) {
  return (
    <div className="space-y-4">
      <section className="rounded-[var(--desk-round)] bg-subtle p-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <strong className="text-sm text-ink1">实际信号跟踪 · {data.horizon} 日</strong>
          <span className="font-mono-num tabular-nums text-ink2">
            {data.from && data.through ? data.from + " — " + data.through : "尚无收盘留档"}
          </span>
        </div>
        <dl className="grid grid-cols-2 gap-4 leading-6 sm:grid-cols-4">
          <div>
            <dt>已完成</dt>
            <dd className="font-mono-num tabular-nums text-lg text-ink1">{data.samples} 笔</dd>
          </div>
          <div>
            <dt>平均涨跌</dt>
            <dd className="text-lg">
              <Change value={data.mean_pct} />
            </dd>
          </div>
          <div>
            <dt>上涨占比</dt>
            <dd className="font-mono-num tabular-nums text-lg text-ink1">
              {data.positive_pct == null ? "—" : data.positive_pct.toFixed(1) + "%"}
            </dd>
          </div>
          <div>
            <dt>最弱一笔</dt>
            <dd className="text-lg">
              <Change value={data.worst_pct} />
            </dd>
          </div>
        </dl>
        <p className="mt-3 text-[11px]">
          {data.sessions} 个信号日 · 等待到期 {data.waiting} 笔 · 行情不连续 {data.missing} 笔
        </p>
      </section>
      <div className="space-y-2 px-1">
        <p className="font-medium text-optic">{data.guard.reason}</p>
        <details className="leading-5">
          <summary className="cursor-pointer text-ink1">查看跟踪口径与降权标准</summary>
          <div className="mt-2 space-y-1">
            <p>
              按最近 60 个收盘留档日，取同一版本每日最多 12 只通过保护条件的标的。以收盘后连续 {data.horizon}{" "}
              个交易日的涨跌计算，不含费用和滑点，也不代表个人成交。缺行情、停牌或无法确认交易日连续时不计收益。
            </p>
            <p>
              暂行标准为至少 5 个信号日、20 笔后，平均涨跌为负且上涨占比低于 45% 时，排序分乘 0.75。达到 10
              日、40 笔，平均跌幅至少 2% 且上涨占比低于 35% 时，排序分降为一半，暂停进入核心。
            </p>
            <p>每次收盘重新核对，条件解除后恢复。原始分保留，参数变化需另行验证和审批。</p>
          </div>
        </details>
      </div>
      {data.stages.length > 0 && (
        <section>
          <h3 className="mb-2 font-semibold text-ink1">按信号日的市场阶段</h3>
          <div className="grid grid-cols-4 gap-y-2 text-right">
            <span className="text-left">阶段</span>
            <span>样本</span>
            <span>平均涨跌</span>
            <span>上涨占比</span>
            {data.stages.map((s) => (
              <div className="contents" key={s.label}>
                <span className="text-left text-ink1">{s.label}</span>
                <span className="font-mono-num tabular-nums">{s.samples}</span>
                <Change value={s.mean_pct} />
                <span className="font-mono-num tabular-nums">{s.positive_pct == null ? "—" : s.positive_pct + "%"}</span>
              </div>
            ))}
          </div>
        </section>
      )}
      {data.changes.length > 0 && (
        <details>
          <summary className="cursor-pointer text-ink1">排序调整记录 · {data.changes.length}</summary>
          <ol className="mt-2 space-y-2">
            {data.changes.map((c) => (
              <li key={c.day}>
                <span className="font-mono-num tabular-nums mr-3">{c.day}</span>
                {c.reason}
              </li>
            ))}
          </ol>
        </details>
      )}
      {data.recent.length > 0 && (
        <details>
          <summary className="cursor-pointer text-ink1">最近完成的 {data.recent.length} 笔</summary>
          <div className="mt-2 space-y-1">
            {data.recent.map((r) => (
              <Link
                className="font-mono-num tabular-nums flex flex-wrap justify-between gap-2 rounded-[var(--subtle-radius)] bg-subtle p-2 hover:text-optic"
                key={r.day + r.symbol}
                href={replayStock(r.symbol, r.day)}
              >
                <span>{r.symbol}</span>
                <span>
                  {r.day} → {r.until.slice(-5)}
                </span>
                <Change value={r.result} />
              </Link>
            ))}
          </div>
        </details>
      )}
    </div>
  );
}

export function StrategyReport({
  strategies,
  active,
  onEvolution,
}: {
  strategies: StrategyArenaSummaryItem[];
  active?: string | null;
  onEvolution?: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [selected, setSelected] = useState("");
  const row =
    strategies.find((s) => s.strategy_id === selected) ??
    strategies.find((s) => s.strategy_id === active) ??
    strategies[0];
  if (!row) return null;
  return (
    <Dialog.Root
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        if (next) setSelected(active || "");
      }}
    >
      <Dialog.Trigger className="desk-button text-optic">
        <Activity aria-hidden size={14} />
        策略成绩单
      </Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay
          aria-hidden={!open || undefined}
          className="pgc-overlay-backdrop fixed inset-0 z-[122] bg-black/50"
        />
        <Dialog.Content
          inert={!open || undefined}
          onClickCapture={(event) => {
            if (!open) {
              event.preventDefault();
              event.stopPropagation();
            }
          }}
          onKeyDownCapture={(event) => {
            if (!open) {
              event.preventDefault();
              event.stopPropagation();
            }
          }}
          onSubmitCapture={(event) => {
            if (!open) {
              event.preventDefault();
              event.stopPropagation();
            }
          }}
          className="pgc-overlay-drawer fixed inset-y-0 right-0 z-[123] flex w-full max-w-[580px] flex-col gap-3 bg-panel p-4 text-xs text-ink2 shadow-2xl sm:inset-y-3 sm:right-3 sm:rounded-card sm:p-5"
        >
          <div className="flex items-center justify-between">
            <div>
              <Dialog.Title className="text-base font-bold text-ink1">策略成绩单</Dialog.Title>
              <Dialog.Description className="mt-1 leading-5">
                先看当时留下的信号，再对照历史回测。
              </Dialog.Description>
            </div>
            <Dialog.Close
              disabled={!open}
              className="grid size-9 place-items-center rounded-full bg-subtle hover:text-optic"
              aria-label="关闭策略成绩单"
            >
              <X size={16} />
            </Dialog.Close>
          </div>
          <PrecisionSelect
            aria-label="查看策略成绩"
            variant="field"
            size="md"
            disabled={!open}
            value={row.strategy_id}
            onChange={(next) => { if (open) setSelected(next); }}
            options={strategies.map((s) => [s.strategy_id, s.name + " · " + s.version_tag] as const)}
          />
          <div
            key={open ? row.strategy_id : "closing"}
            className="min-h-0 flex-1 space-y-4 overflow-y-auto overscroll-contain pb-6"
          >
            {open && row.tracking?.through && (
              <Link
                className="desk-button !text-optic"
                onClick={(event) => {
                  if (!open) {
                    event.preventDefault();
                    event.stopPropagation();
                  }
                }}
                href={
                  "/review?" +
                  new URLSearchParams({
                    tab: "signals",
                    day: row.tracking.through,
                    strategy: row.strategy_id,
                    horizon: String(row.tracking.horizon),
                  })
                }
              >
                逐股核验到期信号
                <ChevronRight size={14} />
              </Link>
            )}
            {row.tracking ? <Outcomes data={row.tracking} /> : <p>暂无可核对的收盘留档。</p>}
            <section className="space-y-2 rounded-[var(--desk-round)] bg-rail p-4">
              <h3 className="font-semibold text-ink1">历史回测</h3>
              {row.verified_picks > 0 ? (
                <p className="font-mono-num tabular-nums">
                  {row.verified_picks} 笔 · 次日平均 <Change value={row.avg_close_pct} /> · 回测胜率{" "}
                  {fmtPct(row.win_rate, 1, false)}
                </p>
              ) : (
                <p>当前版本暂无可核对的回测样本。</p>
              )}
              <p className="text-[11px]">
                事后按策略重新筛选，与实际跟踪分开统计。不能用回测胜率推算个股上涨概率。
              </p>
            </section>
            {open && onEvolution && (
              <Dialog.Close
                disabled={!open}
                className="desk-button text-optic"
                onClick={() => { if (open) onEvolution(); }}
              >
                查看回测和版本记录
                <ChevronRight size={14} />
              </Dialog.Close>
            )}
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
