"use client";

import { useEffect, useState } from "react";
import { MessageSquareText, RefreshCw } from "lucide-react";
import type { ApiBarrageMuteItem } from "@pgc-ai/api-contract";
import { localTime } from "@/components/barrage/BarrageParts";
import { barrageApi } from "@/lib/barrageApi";
import { useBarrageStore } from "@/stores/useBarrageStore";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";

export function OpsBarrageCard() {
  const generation = useAuthStore((s) => s.generation);
  return <BarrageSettings key={generation} />;
}

export function BarrageSettings() {
  const [enabled, setEnabled] = useState<boolean>();
  const [mutes, setMutes] = useState<ApiBarrageMuteItem[]>([]);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState(false);
  const [version, setVersion] = useState(0);
  const toast = useTerminalStore((s) => s.pushToast);

  useEffect(() => {
    let active = true;
    setBusy(true);
    setError(false);
    Promise.all([barrageApi.getSettings(), barrageApi.getMutes()]).then(([settings, rows]) => {
      if (active) {
        setEnabled(settings.enabled);
        setMutes(rows);
      }
    }).catch(() => {
      if (active) setError(true);
    }).finally(() => {
      if (active) setBusy(false);
    });
    return () => { active = false; };
  }, [version]);

  async function toggle() {
    if (busy || error || enabled === undefined) return;
    setBusy(true);
    try {
      const result = await barrageApi.setEnabled(!enabled);
      setEnabled(result.enabled);
      useBarrageStore.getState().setEnabled(result.enabled);
      toast({ title: result.enabled ? "全站弹幕已开启" : "全站弹幕已暂停", tone: "success" });
    } catch {
      toast({ title: "弹幕设置未保存，请稍后再试", tone: "warn" });
    } finally {
      setBusy(false);
    }
  }

  async function unmute(id: string) {
    if (busy || error) return;
    setBusy(true);
    try {
      await barrageApi.unmute(id);
      setMutes((rows) => rows.filter((row) => row.user_id !== id));
      toast({ title: "已解除禁言", tone: "success" });
    } catch {
      toast({ title: "解除禁言失败，请刷新名单", tone: "warn" });
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-label="全站弹幕管理" className="panel-card space-y-3 p-4 text-xs text-ink1">
      <div className="flex flex-wrap items-center gap-2">
        <MessageSquareText size={16} className="text-optic" />
        <h3 className="text-sm font-semibold">全站弹幕</h3>
        <span className="text-ink2">{error ? "读取失败" : enabled === undefined ? "读取中…" : enabled ? "已开启" : "已暂停"}</span>
        <button type="button" role="switch" aria-label="全站弹幕总开关" aria-checked={!!enabled}
          disabled={busy || error || enabled === undefined} onClick={toggle}
          className="ml-auto flex items-center gap-2 rounded-lg px-2 py-1.5 text-ink2 hover:bg-subtle disabled:opacity-60">
          {enabled !== undefined && (enabled ? "暂停弹幕" : "开启弹幕")}
          <span className="flex h-5 w-9 items-center rounded-full bg-ink2/20 p-0.5" aria-hidden="true">
            <span className={"h-4 w-4 rounded-full transition-transform " + (enabled ? "translate-x-4 bg-optic" : "bg-ink2")} />
          </span>
        </button>
      </div>
      <div className="flex items-center gap-2 border-t border-hairline pt-2">
        <h4 className="font-semibold">禁言名单</h4>
        {!error && enabled !== undefined && <span className="font-mono-num tabular-nums text-ink2">{mutes.length} 人</span>}
        <button type="button" className="desk-button ml-auto" disabled={busy} aria-label="刷新弹幕设置和名单"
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
                <button type="button" disabled={busy} onClick={() => unmute(row.user_id)}
                  className="shrink-0 rounded-lg bg-optic/10 px-3 py-1.5 text-optic hover:bg-optic/20">解禁</button>
              </li>
            ))}
          </ul>
        )}
    </section>
  );
}
