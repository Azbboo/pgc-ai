"use client";

import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { tradingAgentApi } from "@/lib/tradingAgentApi";
import { ApiError } from "@/lib/httpClient";
import { refreshMemberViews } from "@/hooks/useMemberChanges";
import {
  BellPlus,
  Calculator,
  Check,
  ChevronDown,
  Crosshair,
  PanelRight,
  RotateCcw,
  Scale,
  X,
} from "lucide-react";
import { editBook, slotIdentity } from "@/lib/bookEdits";
import { SlotChangeDialog } from "@/components/shared/SlotChangeDialog";
import { api } from "@/lib/api";
import { fmtPrice } from "@/lib/formatters";
import { defaultScenario, payoff, sizeScenario, formatWeight, type Lines } from "@/lib/riskScenario";
import { poolLevels } from "@/lib/researchPoolLevels";
import { fail } from "@/components/screener/studyModel";
import { useAuthRedirect } from "@/hooks/useAuthRedirect";
import { useTerminalStore, useAuthStore } from "@/stores/useTerminalStore";
import type { PositionSlot, UniversalKlineResponse, ResearchPoolItem } from "@/types/terminal";
import s from "./RiskSandbox.module.css";

type CardProps = {
  kdata: UniversalKlineResponse;
  plan?: ResearchPoolItem;
  source: "pool" | "draft" | "estimate";
  onClose: () => void;
};

function Amount({
  value,
  onChange,
  title,
  max = 999999,
}: {
  value: number;
  onChange: (next: number) => void;
  title: string;
  max?: number;
}) {
  const [draft, setDraft] = useState<{ value: number; text: string }>();
  const typing = draft && draft.value === value;
  return (
    <input
      className="font-mono-num"
      inputMode="decimal"
      aria-label={title}
      aria-invalid={!(value > 0 && value <= max)}
      autoComplete="off"
      maxLength={12}
      value={typing ? draft.text : value > 0 ? value.toFixed(2) : ""}
      placeholder="—"
      onFocus={(e) => e.currentTarget.select()}
      onChange={(e) => {
        const text = e.target.value.trim();
        const n = Number(text);
        const ready = /^\d*\.?\d{0,2}$/.test(text) && n > 0 && n <= max;
        const amount = ready ? n : 0;
        setDraft({ text, value: amount });
        onChange(amount);
      }}
      onBlur={() => {
        if (value > 0) setDraft(undefined);
      }}
    />
  );
}

const priceFields = [
  ["trig", "观察价", "text-gold"],
  ["stop", "防守价", "text-down"],
  ["target", "目标价", "text-up"],
] as const;
const money = (n: number) =>
  n >= 1e5 ? (n / 1e4).toFixed(2) + " 万" : n.toLocaleString("zh-CN", { maximumFractionDigits: 2 }) + " 元";

export function RiskSandboxCard({ kdata, plan, source, onClose }: CardProps) {
  const entry = useTerminalStore((s) => s.customTrigPrice);
  const stop = useTerminalStore((s) => s.customStopPrice);
  const target = useTerminalStore((s) => s.customTargetPrice);
  const setPrices = useTerminalStore((s) => s.setCustomPrices);
  const setPick = useTerminalStore((s) => s.setPickMode);
  const picking = useTerminalStore((s) => s.pickMode);
  const setBudget = useTerminalStore((s) => s.setSandboxConfig);
  const [capitalWan, setCapitalWan] = useState(() => useTerminalStore.getState().sandboxCapitalWan);
  const [riskPct, setRiskPct] = useState(() => useTerminalStore.getState().sandboxRiskPct);
  const slots = useTerminalStore((s) => s.slots);
  const [choices, setChoices] = useState<{ rows: PositionSlot[]; basis: string }>();
  const [busy, setBusy] = useState<"alerts" | "slot">();
  const [right, setRight] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const folded = collapsed || !!picking;
  const [reset, setReset] = useState(0);
  const accessToken = useAuthStore((s) => s.accessToken);
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const client = useQueryClient();
  const settings = useQuery({
    queryKey: ["advisor", owner, "profile"],
    enabled: !!owner && !!accessToken,
    queryFn: () => tradingAgentApi.getProfile(accessToken),
    gcTime: 0,
    retry: false,
    refetchOnWindowFocus: true,
  });
  const profile = !settings.isError && owner && settings.data?.user_id === owner ? settings.data : undefined;
  const say = useTerminalStore((s) => s.pushToast);
  const login = useAuthRedirect();
  const lines: Lines = { trig: entry, stop, target };
  const levels = poolLevels(plan);
  const conflict = source === "pool" ? levels?.conflict : "";
  const metric = conflict ? null : payoff(lines);
  const result = conflict ? null : sizeScenario(lines, { capitalWan, riskPct });
  const name = kdata.name;
  const symbol = kdata.symbol;
  const ready = Number.isFinite(kdata.quote.price) && kdata.quote.price > 0;
  const reference = source === "pool" ? { pool_id: plan?.pool_id, version: plan?.version } : undefined;
  const context = JSON.stringify([
    symbol,
    entry,
    stop,
    target,
    capitalWan,
    riskPct,
    source,
    reference,
    profile?.revision,
    slots.map((slot) => [slot.slot_idx, slot.symbol, slot.locked_at, slot.planned_pct]),
  ]);
  const canSave = ready && !!result?.shares && (!owner || !settings.isPending);
  const fromPlan = !!levels;
  const issue = !ready
    ? "行情暂缺，暂不保存。"
    : conflict
      ? conflict + "。可修改为自定义试算，原计划不变。"
      : !metric
        ? "请输入正数，最多两位小数。防守价应低于观察价，目标价应高于观察价。"
        : !result
          ? "请核对资金和单笔限亏，限亏比例需大于 0 且不超过 100%。"
          : !result.shares
            ? "可用资金或限亏额不足 100 股，无法按当前数量写入。"
            : "";
  const active = () => useAuthStore.getState().accessToken === accessToken;

  function staleError(error: unknown) {
    if (owner && active() && error instanceof ApiError && [404, 409].includes(error.status)) {
      void refreshMemberViews(client, owner, "advisor");
    }
  }

  async function alerts() {
    if (!metric || !ready || busy) return;
    if (!accessToken) return login("登录后可保存观察与防守提醒");
    setBusy("alerts");
    try {
      const { rules, created } = await api.savePricePair(accessToken, {
        symbol,
        name,
        source: "sandbox",
        entry,
        stop,
        ...reference,
      });
      if (!active()) return;
      useTerminalStore.getState().setMonitorRules(rules);
      say({
        title: name + (created ? " · 已保存两条提醒" : " · 两条提醒已存在"),
        description: "观察 " + fmtPrice(entry) + "　防守 " + fmtPrice(stop),
        tone: "success",
      });
    } catch (e) {
      staleError(e);
      if (active()) say({ title: "提醒未保存", description: fail(e), tone: "danger" });
    } finally {
      setBusy(undefined);
    }
  }

  function preview() {
    if (!accessToken) return login("登录后可写入五格盯盘计划");
    if (!useTerminalStore.getState().bookBase || !slots.length)
      return say({ title: "计划尚未载入，稍后再试", tone: "info" });
    const spot = slots.find((x) => x.symbol === symbol) ?? slots.find((x) => !x.symbol);
    setChoices({ rows: spot ? [spot] : slots, basis: context });
  }
  async function confirm(slot: PositionSlot) {
    if (!accessToken || busy || !canSave || !result || !active() || !choices) return;
    if (choices.basis !== context) {
      setChoices(undefined);
      return say({ tone: "warn", title: "试算价位有变化，请重新核对" });
    }
    setBusy("slot");
    const index = slot.slot_idx;
    const weight = Number(result.weight.toFixed(1));
    try {
      const saved = await editBook(accessToken, {
        kind: "slot",
        index,
        ...slotIdentity(slot),
        basis: { profile_revision: profile?.revision, ...reference },
        value: {
          slot_idx: index,
          symbol,
          name,
          theme: kdata.industry || "",
          trig: entry,
          stop,
          target,
          planned_pct: weight,
          note: "沙盘估算 " + result.shares + " 股，盈亏比 " + result.ratio.toFixed(2) + " 比 1",
          status: "WAITING",
        },
      });
      if (saved && active())
        say({
          tone: "success",
          title: name + " 已写入第 " + (index + 1) + " 格",
          description: "试算占比 " + weight + "%，共 " + result.shares + " 股",
        });
    } catch (e) {
      staleError(e);
      if (active()) say({ tone: "danger", title: "计划未保存", description: fail(e) });
    } finally {
      setBusy(undefined);
      setChoices(undefined);
    }
  }
  const caption =
    source === "pool"
      ? "作战池 · 按区间上沿"
      : source === "draft"
        ? "自定义试算"
        : "按快照试算 · 防守 −6%　目标 +15%";
  return (
    <section aria-label="盈亏试算" className={s.card + " pgc-pop-in"} data-right={right} data-folded={folded}>
      {choices && (
        <SlotChangeDialog
          slots={choices.rows}
          saving={busy === "slot"}
          next={{ name, entry, stop, target, weight: result?.weight }}
          stale={choices.basis !== context || !canSave}
          comparison={{ slots, limit: profile?.max_single_pos_pct }}
          onConfirm={confirm}
          onCancel={() => setChoices(undefined)}
        />
      )}
      <header className={s.top}>
        <button
          className={s.title}
          type="button"
          aria-expanded={!folded}
          onClick={() => {
            if (picking) setPick(null);
            setCollapsed(!folded);
          }}
        >
          <Calculator size={15} />
          {picking ? "取消取价" : "盈亏沙盘"}
          <ChevronDown className={folded ? "rotate-180" : ""} size={13} />
        </button>
        <span className="font-mono-num text-optic">
          {metric ? "盈亏比 " + metric.ratio.toFixed(2) + ":1" : "待核对"}
        </span>
        {!folded && (
          <>
            <button
              type="button"
              title={fromPlan ? "恢复作战池价位" : "按快照重新试算"}
              aria-label="重置试算价位"
              onClick={() => {
                setPrices({ ...defaultScenario(plan, kdata.quote.price), symbol });
                setReset((n) => n + 1);
              }}
            >
              <RotateCcw size={14} />
            </button>
            <button
              type="button"
              className={s.dock}
              aria-label="切换沙盘位置"
              title={right ? "靠左" : "靠右"}
              onClick={() => setRight(!right)}
            >
              <PanelRight size={14} />
            </button>
          </>
        )}
        <button
          type="button"
          aria-label="关闭盈亏沙盘"
          onClick={() => {
            setPick(null);
            onClose();
          }}
        >
          <X size={15} />
        </button>
      </header>
      {!folded && (
        <>
          <p className={s.caption}>{caption}</p>
          <div className={s.prices} key={reset}>
            {priceFields.map(([field, title, color]) => (
              <div className={color} key={field}>
                <div className="flex items-center justify-between gap-1">
                  {title}
                  {field !== "target" && (
                    <button
                      title={"在图上点选" + title}
                      aria-pressed={picking === field}
                      type="button"
                      onClick={() => setPick(picking === field ? null : field)}
                      aria-label={"点选" + title}
                    >
                      <Crosshair size={13} />
                    </button>
                  )}
                </div>
                <Amount
                  title={title}
                  value={lines[field]}
                  onChange={(value) => setPrices({ [field]: value, symbol, pinned: true })}
                />
              </div>
            ))}
          </div>
          <div className={s.money}>
            <label>
              资金（万）
              <Amount
                title="资金（万）"
                max={1e6}
                value={capitalWan}
                onChange={(v) => {
                  setCapitalWan(v);
                  if (v) setBudget({ capitalWan: v });
                }}
              />
            </label>
            <label>
              限亏（%）
              <Amount
                title="单笔限亏比例"
                max={100}
                value={riskPct}
                onChange={(v) => {
                  setRiskPct(v);
                  if (v) setBudget({ riskPct: v });
                }}
              />
            </label>
          </div>
          <div aria-live="polite">
            {issue ? (
              <p className={s.issue}>{issue}</p>
            ) : (
              result && (
                <div className={s.results}>
                  <div>
                    <span>试算持仓</span>
                    <b className="font-mono-num">{result.shares.toLocaleString("zh-CN")} 股</b>
                    <span className="font-mono-num">
                      {formatWeight(result.weight)} · {money(result.cost)}
                    </span>
                  </div>
                  <div>
                    <span>到达目标 / 防守</span>
                    <b className="font-mono-num text-up">+{money(result.profit)}</b>
                    <strong className="font-mono-num text-down">−{money(result.loss)}</strong>
                  </div>
                </div>
              )
            )}
          </div>
          {result && result.shares > 0 && profile && result.weight > profile.max_single_pos_pct + 1e-8 && (
            <p className="mt-1 text-[11px] text-gold">
              高于参谋设置的单只上限 <b className="font-mono-num">{profile.max_single_pos_pct}%</b>
              ，保存前请核对。
            </p>
          )}
          <p className={s.note}>
            按 100 股向下取整，未计费用与滑点。
            {result && (
              <>
                限亏额 <span className="font-mono-num">{money(result.limit)}</span>
              </>
            )}
          </p>
          <div className={s.actions}>
            <button type="button" disabled={!!busy || !metric || !ready} onClick={alerts}>
              <BellPlus size={15} />
              {busy === "alerts" ? "保存中…" : "设双价提醒"}
            </button>
            <button type="button" disabled={!!busy || !canSave} onClick={preview}>
              {busy === "slot" ? <Check size={15} /> : <Scale size={15} />}
              {busy === "slot" ? "保存中…" : "写入五格计划"}
            </button>
          </div>
        </>
      )}
    </section>
  );
}
