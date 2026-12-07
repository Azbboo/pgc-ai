"use client";

import { useEffect, useState } from "react";
import { Bell, Lock, Plus, Trash2 } from "lucide-react";
import type { ApiUsMonitorRuleCreateRequest } from "@pgc-ai/api-contract";
import { useAuthRedirect } from "@/hooks/useAuthRedirect";
import { usApi } from "@/lib/usApi";
import {
  useAuthStore,
  useRealtimeTickStore,
  useTerminalStore,
} from "@/stores/useTerminalStore";

type UsRuleType = ApiUsMonitorRuleCreateRequest["rule_type"];

const RULE_TYPE_OPTIONS: Array<{ value: UsRuleType; label: string; asset: "OPTION" | "EQUITY" }> = [
  { value: "OPTION_PRICE_ABOVE", label: "合约价格上破", asset: "OPTION" },
  { value: "OPTION_PRICE_BELOW", label: "合约价格下破", asset: "OPTION" },
  { value: "OPTION_IV_ABOVE", label: "隐含波动率高于", asset: "OPTION" },
  { value: "OPTION_IV_BELOW", label: "隐含波动率低于", asset: "OPTION" },
  { value: "GEX_WALL_TOUCH", label: "触及 GEX 关键墙位", asset: "EQUITY" },
  { value: "ZERO_GAMMA_CROSS", label: "穿越零伽马翻转位", asset: "EQUITY" },
];

export function UsMonitorRulesPane({ underlying }: { underlying: string }) {
  const accessToken = useAuthStore((s) => s.accessToken);
  const usRules = useTerminalStore((s) => s.usRules);
  const setUsRules = useTerminalStore((s) => s.setUsRules);
  const usSelectedContract = useTerminalStore((s) => s.usSelectedContract);
  const usPrefillRuleSymbol = useTerminalStore((s) => s.usPrefillRuleSymbol);
  const clearUsPrefillRuleSymbol = useTerminalStore((s) => s.clearUsPrefillRuleSymbol);
  const pushToast = useTerminalStore((s) => s.pushToast);

  const usRuleAlerts = useRealtimeTickStore((s) => s.usRuleAlerts);
  const clearUsRuleAlerts = useRealtimeTickStore((s) => s.clearUsRuleAlerts);
  const redirectToLogin = useAuthRedirect();

  const [ruleType, setRuleType] = useState<UsRuleType>("OPTION_PRICE_ABOVE");
  const [symbol, setSymbol] = useState(underlying);
  const [threshold, setThreshold] = useState("5.00");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (usPrefillRuleSymbol) {
      setSymbol(usPrefillRuleSymbol);
      clearUsPrefillRuleSymbol();
    } else if (usSelectedContract && usSelectedContract.underlying === underlying) {
      setSymbol(usSelectedContract.occ_symbol);
    } else {
      setSymbol(underlying);
    }
  }, [underlying, usSelectedContract, usPrefillRuleSymbol, clearUsPrefillRuleSymbol]);

  useEffect(() => {
    if (!accessToken) {
      setUsRules([]);
      return;
    }
    let alive = true;
    usApi
      .listRules(accessToken)
      .then((rules) => {
        if (alive) setUsRules(rules);
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, [accessToken, setUsRules]);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!accessToken) {
      redirectToLogin("登录后可创建并保存美股期权盯盘告警规则");
      return;
    }
    const cleanSym = symbol.trim().toUpperCase();
    const numVal = Number(threshold);
    if (!cleanSym) {
      pushToast({ title: "请输入监控合约或标的代号", tone: "warn" });
      return;
    }
    if (!Number.isFinite(numVal) || numVal <= 0) {
      pushToast({ title: "触发阈值必须大于 0", tone: "warn" });
      return;
    }

    const meta = RULE_TYPE_OPTIONS.find((o) => o.value === ruleType);
    const assetClass: "OPTION" | "EQUITY" = cleanSym.startsWith("O:") ? "OPTION" : meta?.asset ?? "EQUITY";

    setBusy(true);
    try {
      const created = await usApi.createRule(accessToken, {
        symbol: cleanSym,
        underlying_symbol: underlying,
        asset_class: assetClass,
        rule_type: ruleType,
        threshold: numVal,
        note: note.trim(),
      });
      setUsRules([created, ...usRules.filter((r) => r.rule_id !== created.rule_id)]);
      setNote("");
      pushToast({ title: `已创建期权规则：${created.symbol}`, tone: "success" });
    } catch (err) {
      pushToast({
        title: "创建规则失败",
        description: err instanceof Error ? err.message : "请检查输入参数",
        tone: "danger",
      });
    } finally {
      setBusy(false);
    }
  };

  const handleToggle = async (ruleId: string, nextEnabled: boolean) => {
    if (!accessToken) {
      redirectToLogin("登录后可修改期权盯盘规则状态");
      return;
    }
    try {
      const updated = await usApi.patchRule(accessToken, ruleId, { enabled: nextEnabled });
      setUsRules(usRules.map((r) => (r.rule_id === ruleId ? updated : r)));
    } catch (err) {
      pushToast({
        title: "更新规则状态失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    }
  };

  const handleDelete = async (ruleId: string) => {
    if (!accessToken) {
      redirectToLogin("登录后可删除期权盯盘规则");
      return;
    }
    try {
      const res = await usApi.deleteRule(accessToken, ruleId);
      if (res.deleted) {
        setUsRules(usRules.filter((r) => r.rule_id !== ruleId));
        pushToast({ title: "已删除该期权规则", tone: "info" });
      }
    } catch (err) {
      pushToast({
        title: "删除规则失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    }
  };

  return (
    <div className="flex h-full min-h-0 flex-col gap-2.5 overflow-y-auto p-3 text-xs">
      {/* Live WS Rule Triggered Alerts */}
      {usRuleAlerts.length > 0 && (
        <div className="rounded-lg border border-gold/50 bg-gold/10 p-2.5">
          <div className="mb-1.5 flex items-center justify-between">
            <span className="flex items-center gap-1 font-bold text-gold">
              <Bell className="h-3.5 w-3.5" />
              实时触发告警 ({usRuleAlerts.length})
            </span>
            <button
              type="button"
              onClick={clearUsRuleAlerts}
              className="text-[10.5px] text-ink2 hover:text-ink1"
            >
              清空
            </button>
          </div>
          <div className="space-y-1">
            {usRuleAlerts.slice(0, 5).map((al) => (
              <div key={al.id} className="rounded bg-panel/80 px-2 py-1 text-[10.5px]">
                <div className="flex items-center justify-between font-semibold text-ink1">
                  <span className="font-mono-num text-gold">{al.symbol}</span>
                  <span className="font-mono-num text-[10px] text-ink2">{al.triggered_at}</span>
                </div>
                <div className="text-ink2">{al.message}</div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Guest Read-Only Notice */}
      {!accessToken && (
        <div className="flex items-center justify-between gap-2 rounded-lg border border-optic/40 bg-optic/10 px-2.5 py-2 text-[11px]">
          <span className="flex items-center gap-1.5 text-ink1">
            <Lock className="h-3.5 w-3.5 text-optic" />
            访客只读模式：登录后可新建与管理期权盯盘告警
          </span>
          <button
            type="button"
            onClick={() => redirectToLogin("登录后可管理个人期权盯盘规则")}
            className="shrink-0 rounded bg-optic px-2 py-0.5 text-[10.5px] font-bold text-slate-950"
          >
            去登录
          </button>
        </div>
      )}

      {/* Create Option Rule Form */}
      <form onSubmit={handleCreate} className="panel-card space-y-2 p-2.5">
        <div className="font-bold text-ink1">新建美股期权 / GEX 盯盘规则</div>
        <div className="grid grid-cols-2 gap-1.5">
          {RULE_TYPE_OPTIONS.map((opt) => (
            <button
              key={opt.value}
              type="button"
              onClick={() => {
                setRuleType(opt.value);
                if (opt.asset === "EQUITY") setSymbol(underlying);
              }}
              className={`rounded border px-2 py-1 text-left text-[10.5px] transition-colors ${
                ruleType === opt.value
                  ? "border-optic/60 bg-optic/15 font-semibold text-optic"
                  : "border-hairline bg-subtle text-ink2 hover:text-ink1"
              }`}
            >
              {opt.label}
            </button>
          ))}
        </div>

        <div className="grid grid-cols-3 gap-1.5">
          <div className="col-span-2">
            <label className="text-[10px] text-ink2">合约代码或标的</label>
            <input
              value={symbol}
              onChange={(e) => setSymbol(e.target.value)}
              placeholder="如 O:NVDA... 或 NVDA"
              className="font-mono-num mt-0.5 w-full rounded border border-hairline bg-subtle px-2 py-1 text-xs text-ink1 outline-none focus:border-optic"
            />
          </div>
          <div>
            <label className="text-[10px] text-ink2">阈值</label>
            <input
              type="number"
              step="0.01"
              min="0.0001"
              value={threshold}
              onChange={(e) => setThreshold(e.target.value)}
              className="font-mono-num mt-0.5 w-full rounded border border-hairline bg-subtle px-2 py-1 text-xs text-ink1 outline-none focus:border-optic"
            />
          </div>
        </div>

        <input
          value={note}
          onChange={(e) => setNote(e.target.value)}
          placeholder="备注（可选，如：突破阻力墙减仓提醒）"
          className="w-full rounded border border-hairline bg-subtle px-2 py-1 text-xs text-ink1 outline-none focus:border-optic"
        />

        <button
          type="submit"
          disabled={busy}
          className="flex w-full items-center justify-center gap-1 rounded-md bg-optic py-1.5 font-bold text-slate-950 hover:opacity-90 disabled:opacity-50"
        >
          <Plus className="h-3.5 w-3.5" />
          {busy ? "提交中..." : "添加期权盯盘规则"}
        </button>
      </form>

      {/* Active Rules List */}
      <div className="space-y-1.5">
        {usRules.length === 0 ? (
          <div className="rounded-lg border border-dashed border-hairline py-6 text-center text-[11px] text-ink2">
            {accessToken ? "暂无美股期权规则，可在左侧 T 型链点击「盯盘」快速填入合约" : "登录后显示个人期权告警规则列表"}
          </div>
        ) : (
          usRules.map((rule) => (
            <div
              key={rule.rule_id}
              className="panel-card flex items-center justify-between gap-2 px-2.5 py-2"
            >
              <div className="min-w-0">
                <div className="flex items-center gap-1.5">
                  <span className="rounded bg-subtle px-1.5 py-0.5 text-[10px] font-semibold text-optic">
                    {rule.rule_label}
                  </span>
                  <span className="font-mono-num truncate font-bold text-ink1">{rule.symbol}</span>
                </div>
                <div className="font-mono-num mt-0.5 text-[10.5px] text-ink2">
                  阈值 <b className="text-gold">{rule.threshold}</b>
                  {rule.note ? ` · ${rule.note}` : ""}
                </div>
              </div>
              <div className="flex shrink-0 items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => void handleToggle(rule.rule_id, !rule.enabled)}
                  className={`rounded border px-2 py-0.5 text-[10px] font-semibold ${
                    rule.enabled !== false
                      ? "border-down/45 bg-down/15 text-down"
                      : "border-hairline bg-subtle text-ink2"
                  }`}
                >
                  {rule.enabled !== false ? "监控中" : "已暂停"}
                </button>
                <button
                  type="button"
                  onClick={() => void handleDelete(rule.rule_id)}
                  title="删除规则"
                  className="rounded p-1 text-ink2 hover:text-up"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          ))
        )}
      </div>
    </div>
  );
}
