"use client";

import { useState } from "react";
import Link from "next/link";
import { ArrowUpRight, BellRing, Check, ClipboardList, LayoutGrid, PencilLine, Undo2 } from "lucide-react";
import type { AdvisorDecision, AgentProposalItem, ResolveSuggestion } from "@/types/tradingAgent";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { TacticalLaunch } from "@/components/workstation/TacticalLaunch";
import { amount, checkEdits, fields, proposalTactical, prose, row, stamp, stateNames, stateOf } from "./proposalDisplay";
import { shortCode } from "./warRoomFormat";

const kinds = {
  BATTLE_PLAN_UPSERT: {
    Icon: ClipboardList,
    name: "独立预案",
    confirm: "确认保存预案",
    effect: "单独存入「交易 · 计划」，保留已有预案。不会记为成交。",
    reverse: "撤销会归档这份预案，仍可在交易计划中找回。",
  },
  RISK_BOOK_PLAN: {
    Icon: LayoutGrid,
    name: "五格计划",
    confirm: "确认占用一格",
    effect: "占用第一个空格，以观察下沿作为触发价。不会覆盖原有格位或记为成交。",
    reverse: "撤销会释放本次占用的格位，并保留原有观察记录。",
  },
  MONITOR_RULE_CREATE: {
    Icon: BellRing,
    name: "盯盘提醒",
    confirm: "确认启用提醒",
    effect: "加入「看盘 · 规则」。只在有效行情满足条件时提醒，相同提醒会沿用。",
    reverse: "撤销会停用这条提醒，可在看盘规则中重新开启。",
  },
  STRATEGY_EVOLUTION: {
    Icon: ClipboardList,
    name: "策略验证",
    confirm: "确认送交验证",
    effect: "将建议提交到待验证列表，当前使用的策略保持不变。",
    reverse: "",
  },
};
const primary =
  "inline-flex min-h-9 items-center justify-center gap-1 rounded-subtle bg-optic px-3 text-xs font-semibold text-[var(--control-ink)] hover:opacity-90 disabled:opacity-45";

function StrategyTerms({ item }: { item: AgentProposalItem }) {
  const diffs = item.payload.diff_items;
  return (
    <div className="space-y-1">
      <p>{prose(item.title)}</p>
      <p className="text-ink2">{prose(item.rationale)}</p>
      {Array.isArray(diffs) &&
        diffs.map((diff, i) => {
          const { field, old, new: updated } = row(diff);
          const readable = (v: unknown) => (typeof v === "number" ? amount(v, "") : prose(v));
          return (
            readable(field) && (
              <div key={i} className="flex flex-wrap justify-between gap-1 rounded-subtle bg-panel px-2 py-1">
                <span>{readable(field)}</span>
                <span className="font-mono-num">
                  {readable(old)} → {readable(updated)}
                </span>
              </div>
            )
          );
        })}
    </div>
  );
}

function Destination({ item }: { item: AgentProposalItem }) {
  const open = useTerminalStore((s) => s.openFullWatch);
  const ref = item.target_ref_id;
  if (!ref) return null;
  if (item.proposal_type === "MONITOR_RULE_CREATE")
    return (
      <button
        type="button"
        className="desk-button !text-optic"
        onClick={() => open(item.symbol, { rightTab: "rules" })}
      >
        看盘规则 <ArrowUpRight size={14} />
      </button>
    );
  if (item.proposal_type === "STRATEGY_EVOLUTION") return null;
  return (
    <Link
      href={"/trade?tab=plans&focusPlan=" + encodeURIComponent(ref.replace(/^slot_/, "slot:"))}
      className="desk-button !text-optic"
    >
      查看计划 <ArrowUpRight size={14} />
    </Link>
  );
}

export function WarRoomProposalCard({
  proposal: item,
  onResolve,
}: {
  proposal: AgentProposalItem;
  onResolve: ResolveSuggestion;
}) {
  const [editing, setEditing] = useState(false);
  const [undoing, setUndoing] = useState(false);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [failure, setFailure] = useState("");
  const [busy, setBusy] = useState(false);
  const type = item.proposal_type;
  const strategy = type === "STRATEGY_EVOLUTION";
  const rule = type === "MONITOR_RULE_CREATE";
  const data = item.payload;
  const risk = item.risk_check;
  const receipt = row(risk.receipt);
  const original = row(risk.original);
  const props = fields(item);
  const status = stateOf(item, Date.now());
  const pending = status === "PENDING";
  const recorded = ["ACCEPTED", "MODIFIED_ACCEPTED"].includes(status);
  const info = Object.prototype.hasOwnProperty.call(kinds, type) ? kinds[type as keyof typeof kinds] : null;
  const tactical = proposalTactical(item);
  const launch = tactical && <TacticalLaunch {...tactical} sourceLabel="提案点位" />;
  if (type === "RESEARCH_POOL_ADD" && tactical) {
    return (
      <article className="flex flex-wrap items-center gap-2 rounded-card bg-subtle p-3 text-xs text-ink1">
        <strong>{item.name || "待买预案建议"}</strong>
        <span className="font-mono-num text-ink2">{shortCode(tactical.symbol)}</span>
        {launch}
      </article>
    );
  }
  if (!info) return <p role="status">建议类型不明，请刷新后重试。</p>;
  const { Icon } = info;
  const canKeep =
    strategy ||
    (!!data.as_of &&
      !!item.symbol &&
      risk.passed === true &&
      props.every((f) => f.unit && Number.isFinite(data[f.key]) && Number(data[f.key]) > 0));
  const canUndo = recorded && !!info.reverse && !receipt.reused && Object.keys(receipt).length > 0;
  const { patch, error } = checkEdits(item, editing ? draft : {});
  const changed = patch && Object.keys(patch).length > 0;

  async function submit(decision: AdvisorDecision) {
    if (busy) return;
    setBusy(true);
    setFailure("");
    try {
      await onResolve(item.proposal_id, decision, decision === "MODIFY_ACCEPT" ? patch : undefined);
      setEditing(false);
      setUndoing(false);
      setDraft({});
    } catch (e) {
      setFailure(e instanceof Error ? e.message : "未能保存，请稍后重试");
    } finally {
      setBusy(false);
    }
  }

  return (
    <article
      aria-label={info.name + " · " + (item.name || shortCode(item.symbol))}
      className="min-w-0 space-y-3 rounded-subtle bg-subtle/75 p-3 text-xs leading-5 text-ink1 sm:p-4"
    >
      <header className="flex flex-wrap items-center gap-2">
        <span className="flex h-8 w-8 items-center justify-center rounded-subtle bg-optic/10 text-optic">
          <Icon size={17} />
        </span>
        <div className="min-w-0">
          <strong className="mr-1.5 text-[13px]">{item.name || info.name}</strong>
          {item.symbol && <span className="font-mono-num text-ink2">{shortCode(item.symbol)}</span>}
          <p className="text-[11px] text-ink2">
            {info.name}
            {typeof receipt.index === "number" && " · 第 " + (receipt.index + 1) + " 格"}
          </p>
        </div>
        <span
          className={
            "ml-auto font-semibold " + (pending ? "text-gold" : recorded ? "text-optic" : "text-ink2")
          }
        >
          {stateNames[status] ?? "待核对"}
        </span>
        {!editing && launch}
      </header>
      {strategy ? (
        <StrategyTerms item={item} />
      ) : (
        <>
          <p className="font-mono-num text-[11px] leading-4 text-ink2">
            {prose(data.basis) || prose(data.as_of) || "行情日期缺失"} · 参考 {amount(data.ref_price)}
          </p>
          <div className={rule ? "" : "grid min-w-0 grid-cols-2 gap-1.5 sm:grid-cols-3"}>
            {props.map(({ key, name, unit }) => (
              <label
                key={key}
                className={
                  "flex min-w-0 rounded-subtle bg-panel/80 px-3 py-2 transition-shadow focus-within:ring-1 focus-within:ring-optic " +
                  (rule ? "flex-wrap items-center justify-between gap-2" : "flex-col")
                }
              >
                <span className="text-ink2">{name}</span>
                {pending && editing ? (
                  <span className="flex min-w-0 items-center gap-1">
                    <input
                      className="font-mono-num w-0 min-w-[70px] flex-1 bg-transparent py-1.5 text-[14px] outline-none"
                      inputMode="decimal"
                      maxLength={9}
                      aria-label={name}
                      value={draft[key] ?? String(data[key])}
                      disabled={busy}
                      onChange={(e) => {
                        setDraft({ ...draft, [key]: e.target.value });
                        setFailure("");
                      }}
                    />
                    {unit}
                  </span>
                ) : (
                  <strong
                    className={"font-mono-num break-words " + (rule ? "text-lg text-optic" : "text-sm")}
                  >
                    {amount(data[key], unit)}
                  </strong>
                )}
                {original[key] != null && original[key] !== data[key] && (
                  <span className="font-mono-num text-[11px] text-ink2">
                    原为 {amount(original[key], unit)}
                  </span>
                )}
              </label>
            ))}
            {!rule && (
              <div className="flex flex-col px-2 py-2 text-ink2">
                单只上限
                <span className="font-mono-num text-sm">{amount(risk.single_pos_cap_pct, "%")}</span>
              </div>
            )}
          </div>
          {typeof risk.requested_pct === "number" && (
            <p className="text-gold">原要求 {amount(risk.requested_pct, "%")} 超出单只上限，起草时已调低。</p>
          )}
          {!!prose(data.note) && <p>{prose(data.note)}</p>}
          <details className="text-ink2">
            <summary className="cursor-pointer hover:text-optic">计算依据与时间</summary>
            <div className="mt-2 space-y-1">
              <p>{prose(data.method) || prose(item.rationale)}</p>
              {!!prose(original.method) && original.method !== data.method && (
                <p>原建议　{prose(original.method)}</p>
              )}
              {data.ma5 != null && (
                <p className="font-mono-num">
                  五日线 {amount(data.ma5)} · 十日线 {amount(data.ma10)}
                </p>
              )}
              {!rule && (
                <p>
                  总仓上限 {amount(risk.position_cap_pct, "%")} · {prose(risk.emotion_stage)}
                </p>
              )}
              <p className="font-mono-num">
                起草于 {stamp(item.created_at)}
                {item.resolved_at ? " · 处理于 " + stamp(item.resolved_at) : ""}
                {risk.undone_at ? " · 撤销于 " + stamp(risk.undone_at) : ""}
              </p>
            </div>
          </details>
        </>
      )}
      {pending && (
        <>
          <p className={canKeep ? "text-ink2" : "text-gold"}>
            {canKeep ? info.effect : "缺少可核对的原始数据，请重新生成。"}
          </p>
          {item.expires_at && (
            <p className="font-mono-num text-[11px] text-ink2">有效至 {stamp(item.expires_at)}（北京时间）</p>
          )}
          {editing && error && (
            <p role="alert" className="text-gold">
              {error}
            </p>
          )}
          <div className="flex flex-wrap items-center gap-1.5">
            {canKeep && (
              <button
                type="button"
                className={primary}
                disabled={busy || !!error || (editing && !changed)}
                onClick={() => void submit(editing ? "MODIFY_ACCEPT" : "ACCEPT")}
              >
                <Check size={15} />
                {busy ? "处理中…" : editing ? "确认修改并" + info.confirm.slice(2) : info.confirm}
              </button>
            )}
            {!strategy && canKeep && (
              <button
                type="button"
                className="desk-button"
                disabled={busy}
                onClick={() => {
                  setEditing(!editing);
                  setDraft({});
                  setFailure("");
                }}
              >
                <PencilLine size={14} />
                {editing ? "取消修改" : "调整数值"}
              </button>
            )}
            {!editing && (
              <button
                type="button"
                disabled={busy}
                className="desk-button ml-auto"
                onClick={() => void submit("REJECT")}
              >
                忽略建议
              </button>
            )}
          </div>
        </>
      )}
      {status === "EXPIRED" && <p className="text-ink2">已过有效期，未执行。请用最新行情重新生成。</p>}
      {status === "REVERSED" && (
        <p className="text-ink2">
          {rule
            ? "这条提醒已停用。"
            : type === "BATTLE_PLAN_UPSERT"
              ? "预案已归档。"
              : "本次占用的格位已释放。"}
        </p>
      )}
      {recorded && (
        <div className="flex flex-wrap items-center gap-2">
          {receipt.reused === true && <p className="w-full text-ink2">沿用了已有的提醒，本次没有新增。</p>}
          {undoing && canUndo && <p className="w-full text-gold">{info.reverse} 后续修改过的内容会保留。</p>}
          {!undoing && <Destination item={item} />}
          {canUndo &&
            (undoing ? (
              <>
                <button type="button" className={primary} disabled={busy} onClick={() => void submit("UNDO")}>
                  确认撤销
                </button>
                <button
                  type="button"
                  className="desk-button"
                  disabled={busy}
                  onClick={() => {
                    setUndoing(false);
                    setFailure("");
                  }}
                >
                  取消
                </button>
              </>
            ) : (
              <button type="button" className="desk-button ml-auto" onClick={() => setUndoing(true)}>
                <Undo2 size={14} />
                撤销本次操作
              </button>
            ))}
        </div>
      )}
      {failure && (
        <p role="alert" className="rounded-subtle bg-gold/10 px-3 py-2 text-gold">
          {failure}
        </p>
      )}
    </article>
  );
}
