"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import * as Dialog from "@radix-ui/react-dialog";
import { X, RotateCcw, GitCompareArrows } from "lucide-react";
import { api } from "@/lib/api";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import type { AuctionFactor, AuctionScanItem } from "@/types/core";

type Choice = { symbol: string; name: string; role?: string };
type Props = { day: string; anchors: Choice[] };
type Field = "high_leader_open" | "core_undertake" | "est_turnover";
const labels: Record<AuctionFactor, string> = { strong: "偏强", mid: "中性", nuke: "偏弱" };
const rules: [Field, string, string][] = [
  ["high_leader_open", "领涨股竞价", "涨幅达到 4.5% 为偏强，跌幅达到 3.5% 为偏弱。"],
  [
    "core_undertake",
    "核心股承接",
    "跌幅达到 2.5% 或强度低于 35 分，优先判为偏弱。否则涨幅达到 1.2% 或强度达到 68 分为偏强。",
  ],
  [
    "est_turnover",
    "两市成交估算",
    "达到 2 万亿元为偏强，低于 1.4 万亿元为偏弱。按竞价额除以历史竞价占比中位数估计。",
  ],
];

function Quote({ item }: { item?: AuctionScanItem | null }) {
  return item ? (
    <span className="font-mono-num">
      {fmtPrice(item.matchPrice)}　{fmtPct(item.aucPct)}　{item.aucStrength} 分
    </span>
  ) : (
    <span className="text-ink2">缺少同日量价或量比</span>
  );
}

function Scenario({ day, leader, core }: { day: string; leader: string; core: string }) {
  const [assumptions, setAssumptions] = useState<Partial<Record<Field, AuctionFactor>>>({});
  const edited = Object.keys(assumptions).length > 0;
  const inquiry = useQuery({
    queryKey: ["auction", "factors", day, leader, core],
    retry: false,
    staleTime: 30_000,
    refetchOnWindowFocus: false,
    queryFn: () => api.auctionLiveFactors(leader, core, day),
  });
  const data = inquiry.data?.trade_date === day ? inquiry.data : null;
  const high = assumptions.high_leader_open ?? data?.high_leader_open;
  const hold = assumptions.core_undertake ?? data?.core_undertake;
  const total = assumptions.est_turnover ?? data?.est_turnover;
  const complete = Boolean(high && hold && total);
  const match = useQuery({
    queryKey: ["auction", "scenario", day, high, hold, total],
    enabled: edited && complete,
    retry: false,
    queryFn: () => api.auctionJudge({ high_leader_open: high!, core_undertake: hold!, est_turnover: total! }),
  });
  const result = edited ? match.data : data?.scenario;
  const basis = data?.basis;
  if (inquiry.isPending)
    return (
      <p role="status" className="p-3 text-ink2">
        核对当日竞价记录…
      </p>
    );
  return (
    <div className="space-y-2">
      {inquiry.isError && (
        <button className="desk-button text-gold" onClick={() => void inquiry.refetch()}>
          资料暂不可用，重新核对
        </button>
      )}
      {rules.map(([key, label, hint]) => {
        const original = data?.[key];
        const selected = assumptions[key] ?? original;
        return (
          <div key={key} className="rounded-xl bg-subtle/75 p-3">
            <div className="mb-1 flex flex-wrap items-center justify-between gap-1.5">
              <b>{label}</b>
              <span className="text-[11px] text-ink2">
                {key === "est_turnover" ? (
                  basis?.estimate != null ? (
                    <span className="font-mono-num">约 {fmtPrice(basis.estimate)} 万亿</span>
                  ) : (
                    "可比记录不足"
                  )
                ) : (
                  <Quote item={key === "high_leader_open" ? data?.dragon_auc : data?.core_auc} />
                )}
              </span>
            </div>
            <div className="mb-1 flex items-center gap-1.5">
              {(["strong", "mid", "nuke"] as const).map((level) => (
                <button
                  key={level}
                  type="button"
                  aria-label={label + "设为" + labels[level]}
                  aria-pressed={selected === level}
                  onClick={() => setAssumptions((previous) => ({ ...previous, [key]: level }))}
                  className="h-8 flex-1 rounded-lg bg-panel text-ink2 transition-colors aria-pressed:bg-optic/20 aria-pressed:text-optic"
                >
                  {labels[level]}
                </button>
              ))}
              <span className={assumptions[key] ? "text-gold" : "text-ink2"}>
                {assumptions[key]
                  ? "手动假设"
                  : !original
                    ? "待补充"
                    : key === "est_turnover"
                      ? "估算"
                      : "实测"}
              </span>
            </div>
            <details className="text-[11px] leading-5 text-ink2">
              <summary className="cursor-pointer hover:text-ink1">
                {original ? "原判断为" + labels[original] + " · " : ""}查看依据
              </summary>
              {hint}
              {key === "est_turnover" && (
                <>
                  <p>
                    取此前 20 个样本日，竞价记录各需至少 1,000 只，覆盖数量相差不超过 10%。不足 5 天不估算。
                  </p>
                  {basis && (
                    <p className="font-mono-num">
                      当日 {basis.count} 只 · 可比 {basis.history_days} 天
                      {basis.auction_yi != null && " · 竞价 " + fmtPrice(basis.auction_yi) + " 亿"}
                      {basis.median_share_pct != null &&
                        " · 历史占比 " + fmtPct(basis.median_share_pct, 3, false)}
                    </p>
                  )}
                </>
              )}
            </details>
          </div>
        );
      })}
      <div role="status" className="p-1 leading-6">
        {edited && (
          <button className="desk-button float-right text-optic" onClick={() => setAssumptions({})}>
            <RotateCcw size={12} />
            还原
          </button>
        )}
        {result ? (
          <>
            <b className={edited ? "text-gold" : "text-optic"}>
              {edited ? "假设推演" : "资料推演"} · {result.scenario_title}
            </b>
            <p>{result.directive}</p>
            <ul className="ml-4 list-disc text-ink2">
              {result.action_checklist.map((item) => (
                <li key={item}>{item}</li>
              ))}
            </ul>
          </>
        ) : !complete ? (
          <p className="text-ink2">补齐三项再推演。手动假设仅在本次查看中使用。</p>
        ) : match.isError ? (
          <button onClick={() => void match.refetch()} className="desk-button">
            推演中断，点此重试
          </button>
        ) : (
          "正在核对…"
        )}
      </div>
    </div>
  );
}

export function AuctionJudgePanel({ day, anchors }: Props) {
  const [leader, setLeader] = useState("");
  const [core, setCore] = useState("");
  const choices = Array.from(new Map(anchors.map((c) => [c.symbol, c])).values());
  return (
    <div className="space-y-3 text-xs text-ink1">
      <div className="grid grid-cols-2 gap-2">
        {(
          [
            ["领涨股", leader, setLeader, core],
            ["核心股", core, setCore, leader],
          ] as const
        ).map(([label, value, set, other]) => (
          <label key={label} className="min-w-0 text-ink2">
            {label}
            <select
              value={value}
              onChange={(e) => set(e.target.value)}
              className="mt-1 h-9 w-full rounded-lg bg-subtle px-2 text-ink1"
            >
              <option value="">选择股票</option>
              {choices
                .filter((c) => c.symbol !== other)
                .map((c) => (
                  <option key={c.symbol} value={c.symbol}>
                    {c.name} · {c.symbol.slice(0, 6)}
                  </option>
                ))}
            </select>
          </label>
        ))}
      </div>
      <Scenario key={[day, leader, core].join("/")} day={day} leader={leader} core={core} />
    </div>
  );
}

export function AuctionScenarioDialog({ day, anchors }: Props) {
  return (
    <Dialog.Root>
      <Dialog.Trigger className="desk-button text-optic">
        <GitCompareArrows size={13} />
        情景核验
      </Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-[120] bg-black/55" />
        <Dialog.Content className="pgc-pop-in fixed left-1/2 top-1/2 z-[121] max-h-[93dvh] w-[min(510px,96vw)] -translate-x-1/2 -translate-y-1/2 overflow-auto rounded-2xl bg-panel p-4 text-ink1 shadow-2xl">
          <div className="flex items-center justify-between gap-1">
            <Dialog.Title className="text-sm font-bold">
              开盘情景 · <time className="font-mono-num">{day}</time>
            </Dialog.Title>
            <Dialog.Close className="desk-button" aria-label="关闭情景核验">
              <X size={15} />
            </Dialog.Close>
          </div>
          <Dialog.Description className="mb-3 text-xs leading-6 text-ink2">
            从当前候选中任选两只，或手动设定假设。切换股票后重置假设，已确认的计划保持不变。
          </Dialog.Description>
          <AuctionJudgePanel day={day} anchors={anchors} />
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
