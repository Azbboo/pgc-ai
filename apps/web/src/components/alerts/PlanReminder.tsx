"use client";

import { useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { BellPlus } from "lucide-react";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { api } from "@/lib/api";
import { ApiError } from "@/lib/httpClient";
import type { Plan } from "@/components/trade/journal";
import { levelLabel, levels, type Level } from "@/components/trade/planModel";
import css from "@/components/trade/TradeDesk.module.css";

const trigger = {
  stop: "STOP_LOSS",
  low: "PRICE_BELOW",
  high: "PRICE_ABOVE",
  target: "PRICE_ABOVE",
} as const;
const sign = { stop: "≤", low: "≤", target: "≥", high: "≥" } as const;

export function PlanReminder({ plan }: { plan: Plan }) {
  const [open, setOpen] = useState(false);
  const [field, setField] = useState<Level>();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const token = useAuthStore((s) => s.accessToken);
  const rules = useTerminalStore((s) => s.monitorRules);
  const visible = useTerminalStore((s) => !s.privacyMode);
  const book = plan.book;
  const available = levels.filter((k) => plan[k] != null && plan[k]! > 0);
  if (!owner || !token || !book || !visible || !available.length) return null;
  const key = field ?? available[0];
  const price = plan[key]!;
  const existing = rules.find(
    (r) =>
      r.plan_link?.plan_id === book.plan_id &&
      r.plan_link?.plan_version === book.version &&
      r.plan_link?.field === key
  );
  const precise = Number(price.toFixed(2)) === price;
  async function submit() {
    if (!book || !token || pending || !precise || existing) return;
    setPending(true);
    setError("");
    try {
      const created = await api.createMonitorRule(token, {
        symbol: plan.symbol,
        name: plan.name,
        rule_type: trigger[key],
        threshold: price,
        note: "第 " + book.generation + " 条确认 · " + levelLabel[key],
        plan_link: { plan_id: book.plan_id, plan_version: book.version, field: key, confirmed: true },
      });
      if (owner !== useAuthStore.getState().authUser?.user_id) return;
      const store = useTerminalStore.getState();
      store.setMonitorRules([created, ...store.monitorRules.filter((r) => r.rule_id !== created.rule_id)]);
      store.pushToast({ title: "已添加预案提醒", description: "到价后仍需核验其他条件", tone: "success" });
      setOpen(false);
    } catch (e) {
      setError(
        e instanceof ApiError && e.status === 409
          ? "计划或已有提醒已更新，请重新核对。"
          : "未能添加，请核对个人提醒额度后重试。"
      );
    } finally {
      setPending(false);
    }
  }
  return (
    <Dialog.Root
      open={open}
      onOpenChange={(next) => {
        if (!pending) {
          setError("");
          setOpen(next);
        }
      }}
    >
      <Dialog.Trigger type="button" className="desk-button">
        <BellPlus size={13} />
        到价提醒
      </Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-[120] bg-black/45" />
        <Dialog.Content className="pgc-pop-in fixed left-1/2 top-1/2 z-[121] w-[min(380px,96vw)] -translate-x-1/2 -translate-y-1/2 space-y-3 rounded-card bg-panel p-4 text-xs leading-5 text-ink1 shadow-2xl">
          <Dialog.Title className="text-sm font-semibold">
            {plan.name} · {book.terms.scenarios[book.terms.primary].label}
          </Dialog.Title>
          <Dialog.Description className="text-ink2">
            只提醒这份预案的一个价位，其他条件需自行核验。修改、恢复或归档预案后，旧提醒暂停。
          </Dialog.Description>
          <div className="grid grid-cols-2 gap-2">
            {available.map((k) => (
              <button
                className={css.secondary}
                key={k}
                aria-pressed={key === k}
                disabled={pending}
                onClick={() => {
                  setField(k);
                  setError("");
                }}
              >
                {levelLabel[k]}{" "}
                <span className="font-mono-num">
                  {sign[k]} {plan[k]}
                </span>
              </button>
            ))}
          </div>
          <p className="font-mono-num">
            现价 {sign[key]} {price} 元 · {key === "stop" ? "个人风险" : "确认计划"}
          </p>
          {(error || !precise || existing) && (
            <p className="text-gold">
              {error || (existing ? "此价位已设置，可到盯盘页管理。" : "请先将预案价格精确到分。")}
            </p>
          )}
          <div className="flex gap-2">
            <Dialog.Close disabled={pending} className={css.secondary}>
              取消
            </Dialog.Close>
            <button
              className={css.primary + " disabled:opacity-40"}
              disabled={pending || !!existing || !precise}
              onClick={() => void submit()}
            >
              {pending ? "保存中…" : "确认添加提醒"}
            </button>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
