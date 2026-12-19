"use client";

import Link from "next/link";
import { useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { useTerminalStore, useAuthStore } from "@/stores/useTerminalStore";
import { fmtPrice } from "@/lib/formatters";
import { readable, type AdvisorActionCard, type AdvisorThoughtState } from "./advisorTypes";
import { applyAdvisorCard, editHabit } from "./advisorWrites";

const titles = {
  add_plan: ["+ 加入今日预案", "已入今日预案"],
  tactical_band: ["落图战术带", "已落图"],
  monitor_rule: ["设盯盘提醒", "已设盯盘提醒"],
  research_thesis: ["存为研究论点", "已存为研究论点"],
  memory: ["确认记住", "已记住"],
};
function details(c: AdvisorActionCard) {
  if (c.type === "research_thesis") return readable(c.title) + " · " + readable(c.thesis);
  if (c.type === "monitor_rule") {
    const labels = {
      PRICE_ABOVE: "涨至",
      PRICE_BELOW: "跌至",
      PCT_SURGE: "涨幅达到",
      STOP_LOSS: "防守价",
      VOL_SPIKE: "量比达到",
    };
    const unit = c.rule_type === "PCT_SURGE" ? "%" : c.rule_type === "VOL_SPIKE" ? "倍" : "元";
    return (
      labels[c.rule_type] +
      " " +
      fmtPrice(c.threshold) +
      unit +
      (c.stop_price ? " · 防守 " + fmtPrice(c.stop_price) : "")
    );
  }
  const [low, high, stop, target] =
    c.type === "add_plan"
      ? [c.strike_low, c.strike_high, c.stop_price, c.target_price]
      : [c.low, c.high, c.stop, c.target];
  return (
    "观察 " + fmtPrice(low) + "–" + fmtPrice(high) + " · 防守 " + fmtPrice(stop) + " · 目标 " + fmtPrice(target)
  );
}

export function AdvisorActionCards({ state, here = false }: { state: AdvisorThoughtState; here?: boolean }) {
  if (state.degraded || (!state.actionCards?.length && !state.memoryPrompts?.length)) return null;
  return <Confirmations state={state} here={here} />;
}
function Confirmations({ state, here }: { state: AdvisorThoughtState; here: boolean }) {
  const client = useQueryClient();
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch);
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const toast = useTerminalStore((s) => s.pushToast);
  const [completed, setCompleted] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const lock = useRef(false);
  const memory = state.memoryPrompts?.[0];

  if (hidden) return <p className="text-xs text-ink1">隐私遮挡中，已暂停保存与落图。</p>;
  if (!owner || owner === "user-demo-trader")
    return (
      <button
        type="button"
        className="desk-button"
        onClick={() => useTerminalStore.getState().openGuestAuthGate("请登录后确认建议", "login")}
      >
        登录后确认建议
      </button>
    );

  async function save(kind: keyof typeof titles, action: () => Promise<void>) {
    if (completed.includes(kind) || lock.current || useAuthStore.getState().authUser?.user_id !== owner) return;
    lock.current = true;
    setBusy(true);
    const generation = useAuthStore.getState().generation;
    try {
      await action();
      if (generation !== useAuthStore.getState().generation) return;
      setCompleted((old) => [...old, kind]);
      toast({ title: titles[kind][1], tone: "success" });
    } catch (error) {
      if (generation !== useAuthStore.getState().generation) return;
      const detail = readable(error instanceof Error ? error.message : "").trim();
      const safe =
        detail.length <= 140 &&
        /[\u4e00-\u9fff]/.test(detail) &&
        !/[\r\n<>\/\\{}@]|[a-z0-9_-]{12,}|密码|密钥|令牌|token|bearer|traceback/i.test(
          detail.replace(/\d+\s*\/\s*\d+/g, "")
        );
      const fallback = kind === "add_plan" ? "预案未完整同步，请到今日预案核对" : "未能完成，请核对后重试";
      toast({ title: safe ? detail : fallback, tone: "warn" });
    } finally {
      lock.current = false;
      setBusy(false);
    }
  }
  return (
    <div className="my-2 space-y-2 text-xs leading-5 text-ink1 [overflow-wrap:anywhere]">
      {state.actionCards?.map((card) => {
        const done = completed.includes(card.type);
        return (
          <div key={card.type} className="rounded-md border border-hairline p-2">
            <div className="font-mono-num mb-1">
              {readable(card.name)} · {details(card)}
            </div>
            {card.type === "research_thesis" && (
              <details>
                <summary>核对反证与依据</summary>
                {readable(card.counter)} {readable(card.evidence)}
              </details>
            )}
            {card.note && <p>{readable(card.note)}</p>}
            <button
              type="button"
              className="rounded-md border border-optic px-2.5 py-1 font-medium hover:bg-subtle"
              disabled={done || busy}
              onClick={() => void save(card.type, () => applyAdvisorCard(client, card, here))}
            >
              {titles[card.type][done ? 1 : 0]}
            </button>
            {done && card.type === "add_plan" && (
              <Link className="ml-3 underline" href="/plan">
                查看预案
              </Link>
            )}
          </div>
        );
      })}
      {memory && !completed.includes("ignore") && (
        <div className="rounded-md bg-subtle p-2">
          <strong>记住这条习惯？</strong>
          <p>
            {readable(memory.title)} · {readable(memory.lesson_text)}
          </p>
          {completed.includes("memory") ? (
            "已记住"
          ) : (
            <>
              <button
                type="button"
                disabled={busy}
                className="desk-button"
                onClick={() => void save("memory", () => editHabit(client, memory))}
              >
                确认记住
              </button>
              <button
                type="button"
                disabled={busy}
                className="ml-2 px-2 py-1"
                onClick={() => setCompleted((prev) => [...prev, "ignore"])}
              >
                忽略
              </button>
            </>
          )}
        </div>
      )}
    </div>
  );
}
