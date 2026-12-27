"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Activity, RefreshCw, Save, Send } from "lucide-react";
import type { ApiOpsAlertConfigView, ApiOpsAlertOverviewResponse } from "@pgc-ai/api-contract";
import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { adminApi } from "@/lib/adminApi";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { opsText, opsTime } from "./opsDiagnostics";

const providers = [
  ["dingtalk", "钉钉群机器人"], ["feishu", "飞书群机器人"], ["generic", "通用加密推送地址"],
] as const;

const limits = [
  ["cooldown_minutes", "告警冷却（分钟，5~120）", 5, 120],
  ["disk_threshold_pct", "磁盘预警（%，60~98）", 60, 98],
  ["stale_threshold_minutes", "停更预警（分钟，3~60）", 3, 60],
] as const;

const field = "h-[34px] w-full min-w-0 rounded-lg border border-hairline bg-subtle px-2.5 text-ink1 placeholder:text-ink2";

function HealthStrip({ runtime, config }: ApiOpsAlertOverviewResponse) {
  const { disk_used_pct: used, disk_free_gb: free, intraday_freshness: market,
    recent_client_errors_24h: errors, last_alert_at: at, last_alert_title: title } = runtime;
  const stale = market.status === "stale";
  const cells = [
    {
      label: "磁盘占用", value: used == null ? "暂无数据" : used + "%",
      note: free == null ? "" : "剩余 " + free + " GB", warn: used != null && used >= config.disk_threshold_pct,
    },
    {
      label: "盘中行情状态", value: stale ? "盘中停更" : market.status === "live" ? "实时正常" : "非交易时段",
      note: stale ? market.stale_seconds == null ? "暂无更新记录" : Math.ceil(market.stale_seconds / 60) + " 分钟"
        : market.last_snapshot_at && opsTime(market.last_snapshot_at), warn: stale,
    },
    { label: "近 24 小时页面异常", value: errors + " 条", warn: errors > 0 },
    { label: "最近巡检告警", value: title ? opsText(title) : "暂无告警", note: at && opsTime(at) },
  ];
  return (
    <dl className="grid grid-cols-2 gap-2 lg:grid-cols-4">
      {cells.map(({ label, value, note, warn }) => (
        <div key={label} className="min-w-0 rounded-lg border border-hairline bg-subtle px-3 py-2.5">
          <dt className="text-ink2">{label}</dt>
          <dd className="mt-1 font-mono-num tabular-nums">
            <strong className={"block text-sm [overflow-wrap:anywhere] " + (warn ? "text-gold" : "")}>{value}</strong>
            {note && <span className="mt-0.5 block text-[11px] text-ink2">{note}</span>}
          </dd>
        </div>
      ))}
    </dl>
  );
}

type Draft = Partial<Record<typeof limits[number][0], string>> & {
  enabled?: boolean;
  provider?: ApiOpsAlertConfigView["provider"];
};

export function OpsAlertForm({ config, onSaved, onTested }: {
  config: ApiOpsAlertConfigView;
  onSaved: (next: ApiOpsAlertOverviewResponse) => Promise<void>;
  onTested: () => void;
}) {
  const toast = useTerminalStore((s) => s.pushToast);
  const [draft, setDraft] = useState<Draft>({});
  const [url, setUrl] = useState("");
  const [clear, setClear] = useState(false);
  const [busy, setBusy] = useState<"save" | "test" | null>(null);
  const mountedRef = useRef(true);
  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);
  const enabled = draft.enabled ?? config.enabled;
  const provider = draft.provider ?? config.provider;
  const configured = config.webhook_configured;
  const address = url.trim();
  const changed = !!address || clear || provider !== config.provider;
  const canTest = configured && !changed && !busy;

  async function save(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    if (address && !/^https:\/\/.+/i.test(address)) {
      toast({ title: "请填写以 https:// 开头的推送地址", tone: "warn" });
      return;
    }
    setBusy("save");
    try {
      const next = await adminApi.updateOpsAlerts({
        enabled, provider,
        cooldown_minutes: Number(draft.cooldown_minutes ?? config.cooldown_minutes),
        disk_threshold_pct: Number(draft.disk_threshold_pct ?? config.disk_threshold_pct),
        stale_threshold_minutes: Number(draft.stale_threshold_minutes ?? config.stale_threshold_minutes),
        ...(clear ? { clear_webhook: true } : address ? { webhook_url: address } : {}),
      });
      if (!mountedRef.current) return;
      await onSaved(next);
      if (!mountedRef.current) return;
      setUrl("");
      setClear(false);
      setDraft({});
      toast({ title: clear ? "已清除推送地址" : "通知设置已保存", tone: "success" });
    } catch {
      if (!mountedRef.current) return;
      toast({ title: "保存失败，请检查推送地址和预警范围后重试", tone: "warn" });
    } finally {
      if (mountedRef.current) setBusy(null);
    }
  }

  async function test() {
    if (!canTest) return;
    setBusy("test");
    try {
      const result = await adminApi.testOpsAlerts();
      if (!mountedRef.current) return;
      if (result.ok) {
        toast({ title: "测试通知已发送", tone: "success" });
        onTested();
      } else {
        toast({ title: "测试通知发送失败，请检查通知渠道与地址", tone: "warn" });
      }
    } catch {
      if (!mountedRef.current) return;
      toast({ title: "测试通知发送失败，请稍后重试", tone: "warn" });
    } finally {
      if (mountedRef.current) setBusy(null);
    }
  }

  return (
    <form aria-label="巡检通知设置" onSubmit={save}>
      <fieldset disabled={!!busy} className="min-w-0 space-y-3">
        <label className="flex cursor-pointer items-start gap-2">
          <input type="checkbox" checked={enabled} className="mt-0.5" onChange={(e) => setDraft({ ...draft, enabled: e.target.checked })} />
          <span className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
            <span className="font-semibold">开启自动巡检通知</span>
            <span className="leading-relaxed text-ink2">自动监控磁盘占用、盘中行情停更与连续采集中断</span>
          </span>
        </label>
        <div className="grid min-w-0 gap-3 sm:grid-cols-3">
          <label className="grid min-w-0 content-end gap-1 text-ink2">
            通知渠道
            <PrecisionSelect variant="field" aria-label="通知渠道" options={providers} value={provider}
              disabled={!!busy} onChange={(value) => setDraft({ ...draft, provider: value })} />
          </label>
          <div className="min-w-0 space-y-1 sm:col-span-2">
            <div className="flex h-5 items-center gap-1">
              <label htmlFor="ops-push-url" className="text-ink2">加密推送地址</label>
              {configured && !clear && <span className="text-[11px] text-ink2 lg:hidden">（留空保留原地址）</span>}
              {(configured || clear) && (
                <button type="button" aria-pressed={clear} className="ml-auto text-optic hover:underline"
                  onClick={() => { setUrl(""); setClear(!clear); }}>
                  {clear ? "撤销清除" : "清除已存地址"}
                </button>
              )}
            </div>
            <input type="password" id="ops-push-url" autoComplete="new-password" maxLength={512}
              className={field + " text-ellipsis placeholder:text-xs"} value={url} disabled={clear} onChange={(e) => setUrl(e.target.value)}
              placeholder={clear ? "保存后将清除已存地址" : configured
                ? `已配置（${config.webhook_preview}），留空保留原地址` : "输入 https:// 开头的机器人推送地址"} />
          </div>
          {limits.map(([key, label, min, max]) => (
            <label key={key} className="grid min-w-0 content-end gap-1 text-ink2">
              {label}
              <input type="number" required min={min} max={max} step={1} value={draft[key] ?? config[key]}
                onChange={(e) => setDraft({ ...draft, [key]: e.target.value })}
                className={field + " font-mono-num tabular-nums"} />
            </label>
          ))}
        </div>
        <div className="flex flex-wrap items-center justify-end gap-2 border-t border-hairline pt-3">
          {(!configured || changed) && <span className="mr-auto text-ink2">
            {clear ? "保存后将停止向原地址推送" : "请先保存通知渠道和地址，再发送测试通知"}
          </span>}
          <button type="button" disabled={!canTest} onClick={test}
            className="inline-flex items-center gap-1.5 rounded-md border border-hairline px-3 py-2 enabled:hover:bg-subtle disabled:cursor-not-allowed disabled:text-ink2">
            <Send size={14} />{busy === "test" ? "发送中…" : "发送测试通知"}
          </button>
          <button type="submit" className="inline-flex items-center gap-1.5 rounded-md bg-optic px-3 py-2 font-semibold text-[var(--control-ink)]">
            <Save size={14} />{busy === "save" ? "保存中…" : "保存通知设置"}
          </button>
        </div>
      </fieldset>
    </form>
  );
}

export function OpsHealthAlertsCard() {
  const generation = useAuthStore((s) => s.generation);
  const client = useQueryClient();
  const mountedRef = useRef(true);
  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);
  const queryKey = ["ops-alerts", generation];
  const { data, isError, isFetching, refetch } = useQuery({
    queryKey, queryFn: adminApi.getOpsAlerts, refetchInterval: 60_000, gcTime: 0,
  });
  async function saved(next: ApiOpsAlertOverviewResponse) {
    // An older in-flight poll must not overwrite the acknowledged settings.
    await client.cancelQueries({ queryKey });
    if (mountedRef.current && useAuthStore.getState().generation === generation) {
      client.setQueryData(queryKey, next);
    }
  }
  return (
    <section aria-label="系统健康与巡检通知" className="panel-card space-y-3 p-4 text-xs text-ink1">
      <div className="flex items-center gap-2">
        <Activity size={16} className="text-optic" />
        <h2 className="text-sm font-bold">系统健康与巡检通知</h2>
        <button type="button" className="desk-button ml-auto" aria-label="刷新系统健康状态" disabled={isFetching}
          onClick={() => void refetch()}><RefreshCw size={14} />刷新</button>
      </div>
      {isError && <p role="alert" className="text-gold">巡检信息更新失败，请刷新重试。</p>}
      {!data && !isError && <p role="status" className="text-ink2">正在读取巡检信息…</p>}
      {data && <>
        <HealthStrip {...data} />
        <OpsAlertForm key={generation} config={data.config} onSaved={saved} onTested={() => { if (mountedRef.current) void refetch(); }} />
      </>}
    </section>
  );
}
