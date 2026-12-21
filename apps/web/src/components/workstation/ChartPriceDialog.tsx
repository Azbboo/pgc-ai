"use client";

import { useState } from "react";
import * as Dialog from "@/components/shared/ControlledDialog";
import { ArrowRight, BellRing, X } from "lucide-react";
import { api } from "@/lib/api";
import { ApiError } from "@/lib/httpClient";
import { fmtPrice } from "@/lib/formatters";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { MonitorRule } from "@/types/terminal";

export type PricePick = {
  mode: "trig" | "stop";
  symbol: string;
  name: string;
  price: number;
  owner?: string;
  rule?: MonitorRule;
};

export function ChartPriceDialog({ pick, close, onMarked }: {
  pick: PricePick;
  close: () => void;
  onMarked?: (mode: PricePick["mode"]) => void;
}) {
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const token = useAuthStore((s) => s.accessToken);
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch);
  const active = useTerminalStore((s) => s.activeSymbol);
  const [input, setInput] = useState(pick.price.toFixed(2));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const { rule, symbol, name, mode } = pick;
  if (owner !== pick.owner || hidden || active !== symbol) return null;
  const title = rule?.rule_label || (mode === "trig" ? "低吸线" : "止损线");
  const price = Number(input);
  const current = () =>
    owner === useAuthStore.getState().authUser?.user_id &&
    useTerminalStore.getState().activeSymbol === symbol &&
    !useTerminalStore.getState().privacyMode;

  async function apply(alert: boolean) {
    if (busy || !current()) return;
    if (!Number.isFinite(price) || price <= 0 || price > 999999 || Number(price.toFixed(2)) !== price)
      return setError("请输入大于零的价格，最多保留两位小数。");
    if (rule && price === rule.threshold) return setError("请先调整提醒价。");
    const st = useTerminalStore.getState();
    if (alert) {
      if (!token || !owner) return;
      const kind = mode === "trig" ? "PRICE_BELOW" : "STOP_LOSS";
      if (
        !rule &&
        st.monitorRules.some((r) => r.rule_type === kind && r.symbol === symbol && r.threshold === price)
      ) {
        return setError("相同价位已有提醒，可在盯盘规则中管理。");
      }
      setBusy(true);
      try {
        if (rule) {
          const rules = await api.repriceMonitorRule(token, rule.rule_id, rule.threshold, price);
          if (owner === useAuthStore.getState().authUser?.user_id) st.setMonitorRules(rules);
        } else {
          const saved = await api.createMonitorRule(token, {
            symbol,
            name,
            rule_type: kind,
            threshold: price,
            note: mode === "trig" ? "图上低吸提醒" : "图上止损提醒",
          });
          if (owner === useAuthStore.getState().authUser?.user_id) {
            const latest = useTerminalStore.getState().monitorRules;
            st.setMonitorRules([saved, ...latest.filter((r) => r.rule_id !== saved.rule_id)]);
          }
        }
      } catch (e) {
        if (e instanceof ApiError && e.status === 409) {
          setError("原提醒已变化，请关闭后重新核对。");
          const fresh = await api.getMonitorRules(token).catch(() => null);
          if (fresh && owner === useAuthStore.getState().authUser?.user_id) st.setMonitorRules(fresh);
        } else
          setError(
            e instanceof ApiError && [403, 429].includes(e.status)
              ? "暂时无法添加，请在盯盘规则中检查可用额度。"
              : "无法确认保存结果，请先核对盯盘规则。"
          );
        return;
      } finally {
        setBusy(false);
      }
    }
    if (!current()) return;
    if (!rule) {
      st.setCustomPrices({ [mode]: price, symbol, pinned: true });
      onMarked?.(mode);
    }
    st.pushToast({
      title: rule ? "已更新提醒价格" : alert ? "已标线并创建提醒" : "已标记参考价",
      description: name + " " + fmtPrice(price),
      tone: "success",
    });
    close();
  }
  return (
    <Dialog.Root
      open
      onOpenChange={(value) => {
        if (!value && !busy) close();
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-[120] bg-black/40" />
        <Dialog.Content className="pgc-pop-in fixed left-1/2 top-1/2 z-[121] w-[min(370px,94vw)] -translate-x-1/2 -translate-y-1/2 rounded-card bg-panel p-4 text-xs text-ink1 shadow-2xl">
          <div className="flex items-center justify-between">
            <Dialog.Title className="text-sm font-semibold">
              {name} · {title}
            </Dialog.Title>
            <Dialog.Close aria-label="取消标线" disabled={busy} className="desk-button">
              <X size={16} />
            </Dialog.Close>
          </div>
          <Dialog.Description className="mb-3 mt-1 leading-5 text-ink2">
            {rule
              ? "仅调整此规则的价格，保留提醒开关与历史记录。"
              : "仅标线会在当前图表保留参考价。" +
                (token ? "开启提醒后，真实行情到价时会通知你。" : "登录后还可开启提醒。")}
          </Dialog.Description>
          <div className="flex items-center gap-3 rounded-xl bg-subtle p-3 transition-shadow focus-within:ring-1 focus-within:ring-optic">
            {rule && (
              <>
                <span className="font-mono-num text-sm text-ink2">{fmtPrice(rule.threshold)}</span>
                <ArrowRight size={15} />
              </>
            )}
            <label htmlFor="chart-level-price" className="shrink-0">
              {rule ? "新价格" : "参考价"}
            </label>
            <input
              id="chart-level-price"
              type="number"
              min="0.01"
              max="999999"
              step="0.01"
              value={input}
              disabled={busy}
              onChange={(e) => {
                setInput(e.target.value);
                setError("");
              }}
              className="font-mono-num min-w-0 flex-1 bg-transparent py-2 text-right text-base text-ink1 outline-none"
            />
          </div>
          {error && (
            <p role="alert" className="mt-2 text-gold">
              {error}
            </p>
          )}
          <div className="mt-4 flex flex-wrap items-center justify-end gap-1">
            <Dialog.Close disabled={busy} className="desk-button mr-auto">
              取消
            </Dialog.Close>
            {!rule && (
              <button className="desk-button !text-optic" disabled={busy} onClick={() => void apply(false)}>
                仅标线
              </button>
            )}
            {token && (
              <button
                className="desk-button !bg-optic !px-3 !text-[var(--control-ink)]"
                disabled={busy}
                onClick={() => void apply(true)}
              >
                <BellRing size={14} />
                {busy ? "保存中…" : rule ? "确认修改提醒" : "标线并提醒"}
              </button>
            )}
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
