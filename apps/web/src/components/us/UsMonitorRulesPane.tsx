"use client";

import { InfoTip } from "@/components/shared/InfoTip";
import { useEffect, useState, type FormEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Bell, Check, Plus, Trash2 } from "lucide-react";
import type { ApiUsMonitorRuleCreateRequest } from "@pgc-ai/api-contract";
import { useGuestAuthGate } from "@/hooks/useAuthRedirect";
import { publishMemberChange } from "@/hooks/useMemberChanges";
import { usApi } from "@/lib/usApi";
import { ApiError } from "@/lib/httpClient";
import { parseOccSymbol } from "@/lib/usOptionsHelpers";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { useUsDay } from "./useUsDay";
import { labelThreshold, readTarget, ruleNames } from "./ruleInput";
import css from "@/components/trade/TradeDesk.module.css";

type Kind = ApiUsMonitorRuleCreateRequest["rule_type"];

export function UsMonitorRulesPane({ underlying }: { underlying: string }) {
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideResearch || s.hideSymbols);
  const owner = useAuthStore((s) => s.authUser?.user_id);
  return hidden ? (
    <p className="p-5 text-xs leading-5 text-ink2">隐私模式已隐藏个人规则及触发记录。</p>
  ) : (
    <RulePanel key={underlying + ":" + owner} underlying={underlying} owner={owner} />
  );
}

function RulePanel({ underlying, owner }: { underlying: string; owner?: string }) {
  const token = useAuthStore((s) => s.accessToken);
  const contract = useTerminalStore((s) => s.usSelectedContract);
  const prefill = useTerminalStore((s) => s.usPrefillRuleSymbol);
  const clear = useTerminalStore((s) => s.clearUsPrefillRuleSymbol);
  const open = useTerminalStore((s) => s.openNotificationDrawer);
  const gate = useGuestAuthGate();
  const push = useTerminalStore((s) => s.pushToast);
  const client = useQueryClient();
  const member = !!token && !!owner && owner !== "user-demo-trader";
  const today = useUsDay();
  const query = useQuery({
    queryKey: ["us-rules", owner],
    queryFn: () => usApi.listRules(token),
    enabled: member,
    staleTime: 10_000,
    retry: false,
    refetchOnWindowFocus: true,
  });
  const [kind, setKind] = useState<Kind>("STOCK_PRICE_ABOVE");
  const [symbol, setSymbol] = useState("");
  const [input, setInput] = useState("");
  const [note, setNote] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [alert, setAlert] = useState("");
  const [busy, setBusy] = useState(false);
  const [remove, setRemove] = useState("");
  const target = readTarget(kind, symbol, input, underlying, today);
  const selected = contract?.underlying === underlying ? contract.occ_symbol : "";
  useEffect(() => {
    if (!prefill) return;
    const parsed = parseOccSymbol(prefill);
    setSymbol(parsed ? prefill : "");
    setKind(parsed ? "OPTION_PRICE_ABOVE" : "STOCK_PRICE_ABOVE");
    setInput("");
    setAlert("");
    setConfirmed(false);
    setNote("");
    clear();
  }, [prefill, clear]);
  function changeKind(k: Kind) {
    if (k === kind) return;
    setKind(k);
    setInput("");
    setAlert("");
    setConfirmed(false);
    if (k.startsWith("OPTION_") && !symbol) setSymbol(selected);
  }
  async function update(work: (t: string) => Promise<unknown>, title: string) {
    if (!member || !token) {
      gate("登录后保存和管理个人盯盘规则");
      return false;
    }
    if (busy) return false;
    setBusy(true);
    setAlert("");
    try {
      await work(token);
      if (owner !== useAuthStore.getState().authUser?.user_id) return false;
      publishMemberChange(owner, "journal");
      await Promise.all([query.refetch(), client.invalidateQueries({ queryKey: ["us-night", owner] })]);
      if (owner !== useAuthStore.getState().authUser?.user_id) return false;
      push({ title, tone: "success" });
      setRemove("");
      return true;
    } catch (e) {
      const reason =
        e instanceof ApiError && [400, 403, 404, 409].includes(e.status)
          ? e.message
          : "无法保存，请刷新并核对规则。";
      setAlert(reason);
      return false;
    } finally {
      setBusy(false);
    }
  }
  async function create(e: FormEvent) {
    e.preventDefault();
    if (target.issue) return setAlert(target.issue);
    if (confirmed && !note.trim()) return setAlert("请写下已确认的个人计划。");
    const ok = await update(
      (t) =>
        usApi.createRule(t, {
          symbol: target.code,
          underlying_symbol: underlying,
          rule_type: kind,
          threshold: target.threshold,
          asset_class: target.option ? "OPTION" : "EQUITY",
          note: note.trim(),
          confirmed_plan: confirmed,
        }),
      "已添加美股规则"
    );
    if (ok) {
      setInput("");
      setNote("");
      setConfirmed(false);
    }
  }
  return (
    <div className="flex h-full min-h-0 flex-col gap-3 overflow-y-auto p-3 text-xs leading-5">
      <div className="flex flex-wrap items-center justify-between gap-1">
        <div className="flex items-center gap-1">
          <span className="font-mono-num text-sm font-semibold">{underlying}</span>
          <InfoTip
            label="提醒触发条件与时段"
            content={[
              kind === "GEX_WALL_TOUCH" &&
                "最近到期的合约中，标的价同时达到参考价和看涨墙位，或同时降至参考价和看跌墙位时记录。",
              kind === "ZERO_GAMMA_CROSS" &&
                "最近到期的零伽马位与跟踪价相差不超过 0.5 美元或 0.5%（取大值），且相邻有效报价在该位两侧时记录。",
              "仅在常规时段核对有效报价。普通触发只进摘要。期权限已采集的前三个到期日，延迟观察需单独开启。",
            ].filter(Boolean).join("\n")}
          />
        </div>
        <button
          className={css.secondary}
          onClick={() => (member ? open("alerts") : gate("登录后查看个人提醒"))}
        >
          <Bell size={13} />
          提醒与离席
        </button>
      </div>
      <form onSubmit={create}>
        <fieldset disabled={busy} className="min-w-0 space-y-2">
          <div className="grid grid-cols-2 gap-1 rounded-subtle bg-rail p-1">
            {(Object.keys(ruleNames) as Kind[]).map((k) => (
              <button
                key={k}
                type="button"
                aria-pressed={k === kind}
                onClick={() => changeKind(k)}
                className="min-h-8 rounded-subtle px-1.5 text-ink2 hover:text-optic aria-pressed:bg-panel aria-pressed:font-semibold aria-pressed:text-optic"
              >
                {ruleNames[k]}
              </button>
            ))}
          </div>
          {target.option && (
            <label className={css.field}>
              <span className="flex justify-between">
                合约代码
                {selected && selected !== symbol && (
                  <button type="button" className="text-optic" onClick={() => setSymbol(selected)}>
                    带入选中合约
                  </button>
                )}
              </span>
              <input
                aria-label="合约代码或标的"
                value={symbol}
                onChange={(e) => {
                  setSymbol(e.target.value);
                  setAlert("");
                }}
                placeholder="可在期权链选中合约后点盯盘"
                maxLength={32}
                className="font-mono-num uppercase"
              />
            </label>
          )}
          <label className={css.field}>
            {kind === "ZERO_GAMMA_CROSS"
              ? "跟踪的翻转位"
              : kind === "GEX_WALL_TOUCH"
                ? "参考价格"
                : "提醒阈值"}
            {target.iv ? " · %" : " · 美元"}
            <input
              type="number"
              inputMode="decimal"
              aria-label="提醒阈值"
              step={target.iv ? "0.01" : "0.0001"}
              min={target.iv ? "0.01" : "0.0001"}
              value={input}
              onChange={(e) => {
                setInput(e.target.value);
                setAlert("");
              }}
              className="font-mono-num"
              placeholder={target.iv ? "例如 35 代表 35%" : "填写价格"}
            />
          </label>
          <label className={css.field}>
            依据
            <input
              maxLength={256}
              value={note}
              placeholder={confirmed ? "写下计划和核对条件" : "选填"}
              onChange={(e) => setNote(e.target.value)}
            />
          </label>
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} />
            关联已确认计划，按偏好主动提示
          </label>
          <button type="submit" className={css.primary + " w-full"}>
            <Plus size={14} />
            保存提醒规则
          </button>
        </fieldset>
      </form>
      {alert && (
        <p className="text-gold" role="alert">
          {alert}
        </p>
      )}
      {!member ? (
        <button className={css.secondary} onClick={() => gate("登录后查看个人规则")}>
          登录管理提醒
        </button>
      ) : query.isError ? (
        <button className={css.secondary} onClick={() => void query.refetch()}>
          规则读取失败，重试
        </button>
      ) : query.isPending ? (
        <p className="text-ink2">读取中…</p>
      ) : !query.data.length ? (
        <p className="py-2 text-center text-ink2">尚无个人规则</p>
      ) : (
        query.data.map((rule) => {
          const id = rule.rule_id;
          const expired = (parseOccSymbol(rule.symbol)?.expiration ?? today) < today;
          const desc = expired
            ? "已到期"
            : rule.over_limit_paused
              ? "超额暂停"
              : rule.enabled
                ? "已启用"
                : "已暂停";
          return (
            <section key={id} className="space-y-1 rounded-card bg-subtle/65 p-3">
              <div className="flex items-start justify-between gap-2">
                <strong className="font-mono-num break-all">{rule.symbol}</strong>
                <span className="shrink-0 text-ink2">{desc}</span>
              </div>
              <div>
                {ruleNames[rule.rule_type as Kind] || rule.rule_label} ·{" "}
                <span className="font-mono-num text-gold">
                  {labelThreshold(rule.rule_type, rule.threshold)}
                </span>
              </div>
              {rule.note && (
                <p className="break-words text-ink2">
                  {rule.confirmed_plan ? "确认计划 · " : ""}
                  {rule.note}
                </p>
              )}
              <div className="flex flex-wrap items-center gap-2">
                {remove === id ? (
                  <>
                    <button disabled={busy} className={css.secondary} onClick={() => setRemove("")}>
                      保留
                    </button>
                    <button
                      disabled={busy}
                      className="text-statusDanger"
                      onClick={() => void update((t) => usApi.deleteRule(t, id), "已删除该规则")}
                    >
                      确认删除规则
                    </button>
                  </>
                ) : (
                  <>
                    {(!expired || rule.enabled) && (
                      <button
                        className="min-h-8 text-optic"
                        disabled={busy}
                        onClick={() =>
                          void update(
                            (t) => usApi.patchRule(t, id, { enabled: !rule.enabled }),
                            rule.enabled ? "已暂停规则" : "已恢复规则"
                          )
                        }
                      >
                        {rule.enabled ? "暂停" : "恢复"}
                      </button>
                    )}
                    {rule.note && !expired && (
                      <button
                        disabled={busy}
                        className="flex min-h-8 items-center gap-1 text-ink2"
                        onClick={() =>
                          void update(
                            (t) => usApi.patchRule(t, id, { confirmed_plan: !rule.confirmed_plan }),
                            "已更新计划状态"
                          )
                        }
                      >
                        <Check size={13} />
                        {rule.confirmed_plan ? "改为普通提醒" : "确认为计划"}
                      </button>
                    )}
                    <button
                      className="desk-button ml-auto"
                      aria-label={"删除规则 " + rule.symbol}
                      disabled={busy}
                      onClick={() => setRemove(id)}
                    >
                      <Trash2 size={14} />
                    </button>
                  </>
                )}
              </div>
            </section>
          );
        })
      )}
    </div>
  );
}
