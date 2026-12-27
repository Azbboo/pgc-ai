"use client";

import { useEffect, useRef, useState } from "react";
import { MessageSquareText, Play, RefreshCw, Zap } from "lucide-react";
import type { ApiBarrageMuteItem, ApiBarrageSettingsResponse } from "@pgc-ai/api-contract";
import { localTime } from "@/components/barrage/BarrageParts";
import { barrageApi } from "@/lib/barrageApi";
import { ApiError } from "@/lib/httpClient";
import { useBarrageStore } from "@/stores/useBarrageStore";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";

export function OpsBarrageCard() {
  const generation = useAuthStore((s) => s.generation);
  return <BarrageSettings key={generation} />;
}

export function BarrageSettings() {
  const [settings, setSettings] = useState<ApiBarrageSettingsResponse>();
  const [mutes, setMutes] = useState<ApiBarrageMuteItem[]>([]);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState(false);
  const [testing, setTesting] = useState(false);
  const [version, setVersion] = useState(0);
  const toast = useTerminalStore((s) => s.pushToast);
  const mountedRef = useRef(true);
  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);
  const disabled = busy || testing || error || !settings;
  const cannotTest = disabled || !settings?.enabled || !settings.strategy_signals_enabled;

  useEffect(() => {
    let active = true;
    setBusy(true);
    setError(false);
    Promise.all([barrageApi.getSettings(), barrageApi.getMutes()]).then(([settings, rows]) => {
      if (active) {
        setSettings(settings);
        setMutes(rows);
      }
    }).catch(() => {
      if (active) setError(true);
    }).finally(() => {
      if (active) setBusy(false);
    });
    return () => { active = false; };
  }, [version]);

  async function toggle(key: keyof ApiBarrageSettingsResponse, label: string) {
    if (disabled || !settings) return;
    setBusy(true);
    try {
      const result = await barrageApi.setSettings({ [key]: !settings[key] });
      if (!mountedRef.current) return;
      // The other switch may have changed while this request was in flight.
      setSettings((prev) => prev ? { ...prev, [key]: result[key] } : result);
      useBarrageStore.getState().setConfig(key === "enabled"
        ? { enabled: result.enabled }
        : { strategySignalsEnabled: result.strategy_signals_enabled });
      toast({ title: label + (result[key] ? "已开启" : "已暂停"), tone: "success" });
    } catch {
      if (!mountedRef.current) return;
      toast({ title: "弹幕设置未保存，请稍后再试", tone: "warn" });
    } finally {
      if (mountedRef.current) setBusy(false);
    }
  }

  async function testSignal() {
    if (cannotTest) return;
    setTesting(true);
    try {
      const item = await barrageApi.testStrategySignal();
      if (!mountedRef.current) return;
      toast({ title: "已试播实盘出股：" + (item.symbol_name || item.symbol), tone: "success" });
    } catch (err) {
      if (!mountedRef.current) return;
      toast({ title: err instanceof ApiError ? err.message : "试播失败，请稍后再试", tone: "warn" });
    } finally {
      if (mountedRef.current) setTesting(false);
    }
  }

  async function unmute(id: string) {
    if (disabled) return;
    setBusy(true);
    try {
      await barrageApi.unmute(id);
      if (!mountedRef.current) return;
      setMutes((rows) => rows.filter((row) => row.user_id !== id));
      toast({ title: "已解除禁言", tone: "success" });
    } catch {
      if (!mountedRef.current) return;
      toast({ title: "解除禁言失败，请刷新名单", tone: "warn" });
    } finally {
      if (mountedRef.current) setBusy(false);
    }
  }

  function renderSwitch(key: keyof ApiBarrageSettingsResponse, label: string) {
    const on = settings?.[key];
    return (
      <>
        <h3 className="font-semibold">{label}</h3>
        <span className="mr-auto text-ink2">{error ? "读取失败" : on === undefined ? "读取中…" : on ? "已开启" : "已暂停"}</span>
        <button type="button" role="switch" aria-label={label + "总开关"} aria-checked={!!on}
          disabled={disabled} onClick={() => toggle(key, label)}
          className="order-last flex items-center gap-2 rounded-lg px-2 py-1.5 text-ink2 hover:bg-subtle disabled:cursor-default">
          {on !== undefined && (on ? "暂停弹幕" : "开启弹幕")}
          <span className="flex h-5 w-9 items-center rounded-full bg-ink2/20 p-0.5" aria-hidden="true">
            <span className={"h-4 w-4 rounded-full transition-transform " + (on ? "translate-x-4 bg-optic" : "bg-ink2")} />
          </span>
        </button>
      </>
    );
  }

  return (
    <section aria-label="全站弹幕管理" className="panel-card space-y-3 p-4 text-xs text-ink1">
      <div className="flex flex-wrap items-center gap-2 [&>h3]:text-sm">
        <MessageSquareText size={16} className="text-optic" />
        {renderSwitch("enabled", "全站弹幕")}
      </div>
      <div className="flex flex-wrap items-center gap-2 border-t border-hairline pt-3">
        <Zap size={16} className="text-optic" />
        {renderSwitch("strategy_signals_enabled", "策略出股弹幕")}
        <button type="button" aria-label="试播一条最新实盘出股" disabled={cannotTest} onClick={testSignal}
          className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-optic/10 px-3 py-2 font-medium text-optic enabled:hover:bg-optic/15 disabled:cursor-not-allowed disabled:bg-subtle disabled:text-ink2 max-sm:order-last max-sm:w-full">
          <Play size={13} aria-hidden="true" />{testing ? "试播中…" : "试播实盘示例"}
        </button>
      </div>
      <div className="flex items-center gap-2 border-t border-hairline pt-2">
        <h4 className="font-semibold">禁言名单</h4>
        {!error && settings && <span className="font-mono-num tabular-nums text-ink2">{mutes.length} 人</span>}
        <button type="button" className="desk-button ml-auto" disabled={busy || testing} aria-label="刷新弹幕设置和名单"
          onClick={() => setVersion((n) => n + 1)}><RefreshCw size={14} /></button>
      </div>
      {error ? <p role="alert" className="text-gold">暂时无法读取弹幕设置和名单，请刷新重试。</p> :
        !mutes.length && !busy ? <p className="text-ink2">暂无禁言用户</p> : (
          <ul className="desk-scroll max-h-72 divide-y divide-hairline overflow-y-auto">
            {mutes.map((row) => (
              <li key={row.user_id} className="flex items-center gap-3 py-2">
                <div className="grid min-w-0 flex-1 gap-1 break-words md:grid-cols-3">
                  <p className="font-medium">{row.display_name} <span className="text-ink2">@{row.username}</span></p>
                  <p className="text-ink2">{row.muted_until
                    ? <time className="font-mono-num tabular-nums">{localTime(row.muted_until, true)} 到期</time>
                    : "永久禁言"}</p>
                  <p className="text-ink2">{row.reason || "未填写原因"}</p>
                </div>
                <button type="button" disabled={disabled} onClick={() => unmute(row.user_id)}
                  className="shrink-0 rounded-lg bg-optic/10 px-3 py-1.5 text-optic hover:bg-optic/20">解禁</button>
              </li>
            ))}
          </ul>
        )}
    </section>
  );
}
