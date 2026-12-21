"use client";

import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { composing } from "@/lib/composition";
import Link from "next/link";
import { useState, type FormEvent } from "react";
import { Bell, BellPlus, BellRing, Plus, Trash2 } from "lucide-react";
import { parseRulePhrase } from "@/components/alerts/rulePhrase";
import { useGuestAuthGate } from "@/hooks/useAuthRedirect";
import { api } from "@/lib/api";
import { ApiError } from "@/lib/httpClient";
import { fmtPrice } from "@/lib/formatters";
import { useAuthStore, useRealtimeTickStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { MonitorRule } from "@/types/terminal";

import {
  type RuleType,
  conditions as CONFIG,
  ruleComparison,
  validThreshold,
  conflict,
  isEnabled,
} from "@/components/alerts/priceRule";

function RuleForm({ symbol, name }: { symbol: string; name: string }) {
  const openGate = useGuestAuthGate();
  const pushToast = useTerminalStore((s) => s.pushToast);
  const [type, setType] = useState<RuleType>("PRICE_BELOW");
  const [value, setValue] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const rules = useTerminalStore((s) => s.monitorRules);
  const [phrase, setPhrase] = useState("");
  const [tip, setTip] = useState("");
  function readPhrase() {
    const parsed = parseRulePhrase(phrase, symbol, name);
    if (!parsed) {
      setValue("");
      return setTip("只识别当前股票的一个明确条件。请改写或手动选择。");
    }
    setPhrase("");
    setType(parsed.type);
    setValue(parsed.price);
    setTip("已填入下方。按单次观测判断，等于设定值也会记录。请核对后添加。");
  }
  const [saving, setSaving] = useState(false);
  const suggested = useTerminalStore((s) => {
    if (!s.customPricesPinned || s.customPricesSymbol !== symbol) return "";
    const price =
      type === "PRICE_BELOW" ? s.customTrigPrice : type === "STOP_LOSS" ? s.customStopPrice : null;
    return price && Number.isFinite(price) && price > 0 ? price.toFixed(2) : "";
  });
  const config = CONFIG[type];
  const text = value ?? suggested;
  const problem = phrase.trim()
    ? "请先填入一句话条件，或清空后手动设置。"
    : !text
      ? ""
      : !validThreshold(text)
        ? "请填 0.01 至 999999 之间的数，最多两位小数。"
        : conflict(rules, symbol, type, Number(text));
  const manual = () => {
    setPhrase("");
    setTip("");
  };

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (saving || problem || !validThreshold(text)) return;
    const token = useAuthStore.getState().accessToken;
    if (!token) {
      openGate("登录后可保存个人盯盘提醒");
      return;
    }
    const threshold = Number(text);
    setSaving(true);
    try {
      const created = await api.createMonitorRule(token, {
        symbol,
        name,
        rule_type: type,
        threshold,
        note: note.trim(),
      });
      if (token !== useAuthStore.getState().accessToken) return;
      const store = useTerminalStore.getState();
      store.setMonitorRules([
        created,
        ...store.monitorRules.filter((entry) => entry.rule_id !== created.rule_id),
      ]);
      setNote("");
      manual();
      setValue("");
      pushToast({ title: `已为${name}添加盯盘提醒`, tone: "success" });
    } catch (e) {
      if (token !== useAuthStore.getState().accessToken) return;
      if (e instanceof ApiError && e.status === 409) {
        const latest = await api.getMonitorRules(token).catch(() => null);
        if (token !== useAuthStore.getState().accessToken) return;
        if (latest) useTerminalStore.getState().setMonitorRules(latest);
      }
      pushToast({
        title: "提醒未保存",
        description:
          e instanceof ApiError && [403, 409].includes(e.status) ? e.message : "请核对提醒条件后重试。",
        tone: "danger",
      });
    } finally {
      setSaving(false);
    }
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-3 px-3 pb-3 pt-1 text-xs">
      <div className="flex items-center gap-2">
        <BellPlus size={16} className="text-optic" />
        <span className="text-[14px] font-semibold text-ink1">
          {name === symbol.split(".")[0] ? <span className="font-mono-num">{name}</span> : name}
        </span>
        {symbol.split(".")[0] !== name && (
          <span className="font-mono-num text-ink2">{symbol.split(".")[0]}</span>
        )}
      </div>
      <details className="rounded-subtle bg-subtle px-3 py-2.5 leading-5">
        <summary className="cursor-pointer text-optic">用一句话设条件</summary>
        <div className="mt-2 flex items-center gap-1">
          <input
            className="h-8 min-w-0 flex-1 rounded-md bg-rail px-2"
            maxLength={100}
            aria-label="描述提醒条件"
            placeholder="如 涨幅超过 3% 提醒我"
            value={phrase}
            onChange={(e) => {
              setPhrase(e.target.value);
              setValue("");
              setTip("");
            }}
            disabled={saving}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !composing(e.nativeEvent)) {
                e.preventDefault();
                readPhrase();
              }
            }}
          />
          <button
            type="button"
            className="desk-button !text-optic"
            disabled={saving || !phrase.trim()}
            onClick={readPhrase}
          >
            填入
          </button>
        </div>
        <p className="mt-1 text-ink2">{tip || "支持跌破、突破、止损、涨幅和量比。只用于当前股票。"}</p>
      </details>
      <div className="grid grid-cols-[minmax(0,2fr)_minmax(0,3fr)] gap-2">
        <PrecisionSelect
          aria-label="提醒条件"
          variant="field"
          value={type}
          disabled={saving}
          options={Object.entries(CONFIG).map(([id, { label }]) => [id as RuleType, label] as const)}
          onChange={(next) => {
            manual();
            setType(next);
            setValue(null);
          }}
        />
        <label className="flex h-9 items-center gap-1 whitespace-nowrap rounded-lg border border-line-strong bg-subtle px-2 text-ink2 transition-[border-color,box-shadow] focus-within:border-optic focus-within:ring-2 focus-within:ring-optic/15">
          <span className="mr-1 shrink-0">{config.condition}</span>
          <input
            type="number"
            step="0.01"
            min="0.01"
            max="999999"
            aria-label="条件数值"
            disabled={saving}
            inputMode="decimal"
            value={text}
            onChange={(e) => {
              manual();
              setValue(e.target.value);
            }}
            placeholder="数值"
            className="font-mono-num min-w-0 flex-1 bg-transparent text-[13px] text-ink1 outline-none"
          />
          {config.unit}
        </label>
      </div>
      <input
        disabled={saving}
        maxLength={200}
        aria-label="提醒备注"
        value={note}
        onChange={(e) => setNote(e.target.value)}
        placeholder="备注（选填）"
        className="h-9 w-full rounded-lg border border-line-strong bg-subtle px-3 text-ink1"
      />
      {text && (
        <p aria-live="polite" className={problem ? "leading-5 text-gold" : "leading-5 text-ink2"}>
          {problem || (
            <>
              {type === "STOP_LOSS" ? "个人风险" : "一般动态"} · {name}{" "}
              <b className="font-mono-num text-ink1">
                {config.condition} {text}
                {config.unit}
              </b>
              {type === "STOP_LOSS" ? "，按偏好提示。" : "，进入摘要。"}
            </>
          )}
        </p>
      )}
      <button
        type="submit"
        disabled={saving || !text || !!problem}
        className="flex h-9 w-full items-center justify-center gap-1 rounded-lg bg-optic text-[13px] font-semibold text-[var(--control-ink)] transition-opacity hover:opacity-90 disabled:opacity-60"
      >
        <Plus size={15} />
        {saving ? "正在添加…" : "添加提醒"}
      </button>
    </form>
  );
}

function RuleList({ symbol }: { symbol: string }) {
  const [filter, setFilter] = useState<"all" | "current" | "paused">("all");
  const rules = useTerminalStore((s) => s.monitorRules);
  const setRules = useTerminalStore((s) => s.setMonitorRules);
  const selectStock = useTerminalStore((s) => s.selectStock);
  const openMenu = useTerminalStore((s) => s.openStockContextMenu);
  const pushToast = useTerminalStore((s) => s.pushToast);
  const openGate = useGuestAuthGate();
  const loggedIn = useAuthStore((s) => Boolean(s.accessToken));
  const [pending, setPending] = useState(false);
  const [deleting, setDeleting] = useState<string | null>(null);

  async function change(rule: MonitorRule, operation: "delete" | "toggle") {
    if (pending) return;
    const token = useAuthStore.getState().accessToken;
    if (!token) {
      openGate("登录后可管理个人盯盘提醒");
      return;
    }
    setPending(true);
    try {
      const result =
        operation === "delete"
          ? await api.deleteMonitorRule(token, rule.rule_id)
          : await api.toggleMonitorRule(token, rule.rule_id, !rule.enabled);
      if (token !== useAuthStore.getState().accessToken) return;
      setRules(result);
      if (operation === "delete") {
        pushToast({ title: `已删除${rule.name}的提醒`, tone: "info" });
        setDeleting(null);
      }
    } catch {
      pushToast({ title: "未能更新提醒，请稍后重试", tone: "danger" });
    } finally {
      setPending(false);
    }
  }

  if (!loggedIn || rules.length === 0) {
    return (
      <div className="flex flex-col items-center gap-2 px-4 py-10 text-center text-xs text-ink2">
        <Bell size={28} className="mb-1 text-optic" strokeWidth={1.5} />
        <strong className="text-[13px] text-ink1">
          {loggedIn ? "还没有盯盘提醒" : "登录后同步盯盘提醒"}
        </strong>
        <span>触发提醒时，可在消息中心查看详情。</span>
        {!loggedIn && (
          <button
            type="button"
            onClick={() => openGate("登录后可配置和同步个人盯盘提醒")}
            className="mt-2 rounded-lg bg-optic/10 px-4 py-2 font-semibold text-optic hover:bg-optic/20"
          >
            立即登录
          </button>
        )}
      </div>
    );
  }

  const groups = {
    all: rules,
    current: rules.filter((r) => r.symbol === symbol),
    paused: rules.filter((r) => !isEnabled(r)),
  };
  return (
    <div className="space-y-2 px-3 py-2 text-xs">
      <div role="group" aria-label="筛选提醒" className="flex rounded-xl bg-subtle p-1 text-ink2">
        {(
          [
            ["all", "全部"],
            ["current", "当前股"],
            ["paused", "暂停"],
          ] as const
        ).map(([key, title]) => (
          <button
            type="button"
            key={key}
            aria-pressed={filter === key}
            onClick={() => {
              setFilter(key);
              setDeleting(null);
            }}
            className="min-h-8 flex-1 whitespace-nowrap rounded-lg aria-pressed:bg-panel aria-pressed:text-optic"
          >
            {title} <span className="font-mono-num">{groups[key].length}</span>
          </button>
        ))}
      </div>
      {!groups[filter].length && (
        <p className="p-3 text-center text-ink2">
          {filter === "paused" ? "没有暂停的提醒" : "当前股票尚未设置提醒"}
        </p>
      )}
      {groups[filter].map((rule) => {
        const compare = ruleComparison(rule);
        return (
          <div
            key={rule.rule_id}
            onContextMenu={(event) => {
              event.preventDefault();
              openMenu({ x: event.clientX, y: event.clientY, symbol: rule.symbol, name: rule.name });
            }}
            className="rounded-subtle bg-subtle/60 px-3 py-2.5 transition-colors hover:bg-subtle"
          >
            <div className="flex items-center gap-2">
              <button
                type="button"
                data-preview-symbol={rule.symbol}
                data-stock-name={rule.name}
                onClick={() => selectStock(rule.symbol, false)}
                className="min-w-0 flex-1 space-y-1 text-left"
              >
                <span className="block truncate text-[13px] font-semibold text-ink1">{rule.name}</span>
                <span className="block">
                  {CONFIG[rule.rule_type].label} ·{" "}
                  {rule.rule_type === "PRICE_BELOW" || rule.rule_type === "STOP_LOSS" ? "≤" : "≥"}{" "}
                  <span className="font-mono-num">
                    {fmtPrice(rule.threshold)}
                    {CONFIG[rule.rule_type].unit}
                  </span>
                </span>
                <span className="font-mono-num block text-[11px] text-ink2">
                  {rule.quote_day && (
                    <span className="mr-1" title={rule.quote_day}>
                      {rule.synced_at
                        ? rule.synced_at.slice(11, 16) + " 快照"
                        : rule.quote_day.slice(5) + " 收盘"}
                    </span>
                  )}
                  {compare.mark} {compare.gap && <span> · {compare.gap}</span>}
                </span>
                {rule.plan_link && (
                  <span className="block text-optic">{rule.plan_link.scenario} · 已确认预案</span>
                )}
                {rule.note && <span className="block truncate text-ink2">{rule.note}</span>}
              </button>
              {rule.plan_stale ? (
                <Link href="/trade?tab=plans" className="rounded bg-gold/10 px-2 py-1 text-gold">
                  旧版暂停
                </Link>
              ) : rule.over_limit_paused ? (
                <Link href="/account?tab=quota" className="rounded bg-gold/10 px-2 py-1 text-gold">
                  超额暂停
                </Link>
              ) : (
                <button
                  type="button"
                  disabled={pending}
                  onClick={() => void change(rule, "toggle")}
                  aria-pressed={rule.enabled}
                  title={rule.enabled ? "暂停提醒" : "重新开启提醒"}
                  className={`min-h-8 rounded-xl px-2 py-1 ${rule.enabled ? "bg-optic/10 text-optic" : "bg-subtle text-ink2"}`}
                >
                  {rule.enabled ? "已开启" : "已暂停"}
                </button>
              )}
              <button
                type="button"
                disabled={pending}
                aria-label={`删除${rule.name}的提醒`}
                onClick={() => setDeleting(rule.rule_id)}
                className="rounded p-1.5 text-ink2 hover:text-statusDanger"
              >
                <Trash2 size={15} />
              </button>
            </div>
            {deleting === rule.rule_id && (
              <div className="mt-2 flex items-center justify-end gap-2">
                <span className="mr-auto">删除此提醒？</span>
                <button
                  type="button"
                  className="px-2 py-1 text-ink2"
                  disabled={pending}
                  onClick={() => setDeleting(null)}
                >
                  取消
                </button>
                <button
                  type="button"
                  className="rounded bg-statusDanger/10 px-2 py-1 text-statusDanger"
                  disabled={pending}
                  onClick={() => void change(rule, "delete")}
                >
                  确认删除
                </button>
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}

export function CopilotRules({ name, symbol }: { name: string; symbol: string }) {
  const alerts = useRealtimeTickStore((s) => s.ruleAlerts);
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch);
  const inbox = useTerminalStore((s) => s.openNotificationDrawer);
  const selectStock = useTerminalStore((s) => s.selectStock);
  const openMenu = useTerminalStore((s) => s.openStockContextMenu);

  if (hidden) return <p className="p-4 text-xs text-ink2">交易隐私遮挡中，已隐藏盯盘规则。</p>;
  return (
    <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain">
      <button className="desk-button m-2 !text-optic" onClick={() => inbox("alerts")}>
        离席盯盘与提醒记录 →
      </button>
      <RuleForm key={symbol} symbol={symbol} name={name} />
      {alerts.length > 0 && (
        <section className="space-y-2 px-3 py-3 text-xs">
          <h3 className="flex items-center gap-1.5 font-medium text-gold">
            <BellRing size={14} />
            最近触发
          </h3>
          {alerts.slice(0, 4).map((alert) => (
            <button
              key={alert.id}
              type="button"
              data-preview-symbol={alert.symbol}
              data-stock-name={alert.name}
              onClick={() => selectStock(alert.symbol, false)}
              onContextMenu={(e) => {
                e.preventDefault();
                openMenu({ x: e.clientX, y: e.clientY, symbol: alert.symbol, name: alert.name });
              }}
              className="w-full rounded-subtle bg-subtle p-3 text-left hover:bg-optic/10"
            >
              <span className="block text-ink1">{alert.message}</span>
              <span className="font-mono-num mt-1 block text-ink2">{alert.ts}</span>
            </button>
          ))}
        </section>
      )}
      <RuleList symbol={symbol} />
    </div>
  );
}
