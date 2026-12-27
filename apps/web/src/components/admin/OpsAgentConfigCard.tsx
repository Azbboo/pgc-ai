"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Play, Radar, Save, Search } from "lucide-react";
import { tradingAgentApi } from "@/lib/tradingAgentApi";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { AdminAgentOpsConfig, AgentSlotKind } from "@/types/tradingAgent";

const TRIGGER_SLOTS: Array<{ id: AgentSlotKind; label: string }> = [
  { id: "PREMARKET_0845", label: "08:45 盘前早报" },
  { id: "AUCTION_0926", label: "09:26 竞价核验" },
  { id: "POSTMARKET_1525", label: "15:25 账本结算" },
  { id: "POSTMARKET_1730", label: "17:30 盘后精选与同步" },
];

export function OpsAgentConfigCard({ hideLegacyModels = false }: { hideLegacyModels?: boolean } = {}) {
  const pushToast = useTerminalStore((s) => s.pushToast);
  const [cfg, setCfg] = useState<AdminAgentOpsConfig | null>(null);
  const [fastModel, setFastModel] = useState("");
  const [reasoningModel, setReasoningModel] = useState("");
  const [bochaKey, setBochaKey] = useState("");
  const [tavilyKey, setTavilyKey] = useState("");
  const [searchEnabled, setSearchEnabled] = useState(true);
  const [maxAutoPicks, setMaxAutoPicks] = useState(5);
  const [pollMinutes, setPollMinutes] = useState(20);
  const [saving, setSaving] = useState(false);
  const [triggering, setTriggering] = useState<string>("");
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const loadConfig = useCallback(async () => {
    try {
      const data = await tradingAgentApi.adminGetAgentConfig();
      if (!mountedRef.current) return;
      setCfg(data);
      setFastModel(data.llm.fast_model ?? "");
      setReasoningModel(data.llm.reasoning_model ?? "");
      setSearchEnabled(data.search.enabled);
      setMaxAutoPicks(data.policy.max_daily_auto_picks);
      setPollMinutes(data.policy.intraday_poll_minutes);
    } catch {
      // handled gracefully
    }
  }, []);

  useEffect(() => {
    void loadConfig();
  }, [loadConfig]);

  const handleSave = async () => {
    setSaving(true);
    try {
      const body: Record<string, unknown> = {
        ...(!hideLegacyModels && { fast_model: fastModel.trim(), reasoning_model: reasoningModel.trim() }),
        search_enabled: searchEnabled,
        max_daily_auto_picks: maxAutoPicks,
        intraday_poll_minutes: pollMinutes,
      };
      if (bochaKey.trim()) body.bocha_api_key = bochaKey.trim();
      if (tavilyKey.trim()) body.tavily_api_key = tavilyKey.trim();
      const updated = await tradingAgentApi.adminUpdateAgentConfig(body);
      if (!mountedRef.current) return;
      setCfg(updated);
      setBochaKey("");
      setTavilyKey("");
      pushToast({ title: "情报与交易参谋设置已保存", tone: "success" });
    } catch {
      if (!mountedRef.current) return;
      pushToast({
        title: "保存配置失败",
        description: "请核对检索与调度设置后重试。",
        tone: "danger",
      });
    } finally {
      if (mountedRef.current) setSaving(false);
    }
  };

  const handleTrigger = async ({ id: slot, label }: (typeof TRIGGER_SLOTS)[number]) => {
    setTriggering(slot);
    try {
      const res = await tradingAgentApi.adminTriggerSlot({ slot_kind: slot });
      if (!mountedRef.current) return;
      pushToast({
        title: `${label} 已完成`,
        description: `产出标的 ${String(res.picks_count ?? 0)} 只`,
        tone: "success",
      });
    } catch {
      if (!mountedRef.current) return;
      pushToast({
        title: `${label} 执行失败`,
        description: "请先核对任务记录，确认执行状态后再试。",
        tone: "danger",
      });
    } finally {
      if (mountedRef.current) setTriggering("");
    }
  };

  return (
    <section className="panel-card p-4">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="flex items-center gap-2 text-sm font-bold text-ink1">
            <Radar className="h-4 w-4 text-optic" />
            情报检索与定时任务
          </h2>
          <p className="mt-0.5 text-[11px] text-ink2">
            设置中外文检索、研判方式与每日同步上限。未配置检索密钥时，使用公开财经信息和站内资料。
          </p>
        </div>
        {cfg && (
          <span className="rounded-subtle border border-optic/40 bg-optic/10 px-3 py-1 text-[11px] font-medium text-optic">
            {cfg.search.status_label}
          </span>
        )}
      </div>

      <div className={`grid grid-cols-1 gap-3 md:grid-cols-2 ${hideLegacyModels ? "" : "lg:grid-cols-4"}`}>
        {!hideLegacyModels && (
          <>
            <div>
              <label className="mb-1 block text-[11px] font-semibold text-ink2">快模型（盘前/盘中抽取）</label>
              <input
                type="text"
                value={fastModel}
                onChange={(e) => setFastModel(e.target.value)}
                placeholder="留空复用默认模型"
                className="w-full rounded-subtle border border-hairline bg-subtle px-3 py-1.5 text-xs text-ink1"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] font-semibold text-ink2">强模型（盘后证伪与会诊）</label>
              <input
                type="text"
                value={reasoningModel}
                onChange={(e) => setReasoningModel(e.target.value)}
                placeholder="留空复用默认模型"
                className="w-full rounded-subtle border border-hairline bg-subtle px-3 py-1.5 text-xs text-ink1"
              />
            </div>
          </>
        )}
        <div>
          <label className="mb-1 block text-[11px] font-semibold text-ink2">
            中文检索密钥 {cfg?.search.bocha_configured ? "（已配置）" : "（未配置）"}
          </label>
          <input
            type="password"
            value={bochaKey}
            onChange={(e) => setBochaKey(e.target.value)}
            placeholder="输入新密钥覆盖，留空保持不变"
            className="w-full rounded-subtle border border-hairline bg-subtle px-3 py-1.5 text-xs text-ink1"
          />
        </div>
        <div>
          <label className="mb-1 block text-[11px] font-semibold text-ink2">
            海外检索密钥 {cfg?.search.tavily_configured ? "（已配置）" : "（未配置）"}
          </label>
          <input
            type="password"
            value={tavilyKey}
            onChange={(e) => setTavilyKey(e.target.value)}
            placeholder="输入新密钥覆盖，留空保持不变"
            className="w-full rounded-subtle border border-hairline bg-subtle px-3 py-1.5 text-xs text-ink1"
          />
        </div>
      </div>

      <div className="mt-3 flex flex-wrap items-center justify-between gap-3 border-t border-hairline pt-3 text-xs">
        <div className="flex flex-wrap items-center gap-4">
          <label className="inline-flex items-center gap-2 text-ink1">
            <input
              type="checkbox"
              checked={searchEnabled}
              onChange={(e) => setSearchEnabled(e.target.checked)}
              className="accent-optic"
            />
            <Search className="h-3.5 w-3.5 text-optic" />
            启用外部联网检索
          </label>
          <label className="inline-flex items-center gap-2 text-ink2">
            每日 S 级自动写入上限
            <input
              type="number"
              min={1}
              max={10}
              value={maxAutoPicks}
              onChange={(e) => setMaxAutoPicks(Number(e.target.value))}
              className="font-mono-num w-14 rounded-subtle border border-hairline bg-subtle px-1.5 py-0.5 text-ink1"
            />
            只
          </label>
          <label className="inline-flex items-center gap-2 text-ink2">
            盘中门控巡检间隔
            <input
              type="number"
              min={5}
              max={60}
              value={pollMinutes}
              onChange={(e) => setPollMinutes(Number(e.target.value))}
              className="font-mono-num w-14 rounded-subtle border border-hairline bg-subtle px-1.5 py-0.5 text-ink1"
            />
            分钟
          </label>
        </div>

        <button
          type="button"
          disabled={saving}
          onClick={() => void handleSave()}
          className="inline-flex items-center gap-2 rounded-subtle bg-optic px-3 py-1.5 text-xs font-semibold text-[var(--control-ink)] hover:opacity-90 disabled:opacity-40"
        >
          <Save className="h-3.5 w-3.5" />
          {saving ? "保存中..." : "保存调度与检索配置"}
        </button>
      </div>

      <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-hairline pt-3">
        <span className="text-[11px] font-semibold text-ink2">手动执行</span>
        {TRIGGER_SLOTS.map((sl) => (
          <button
            key={sl.id}
            type="button"
            disabled={triggering !== ""}
            onClick={() => void handleTrigger(sl)}
            className="inline-flex items-center gap-1 rounded-subtle border border-hairline bg-subtle px-3 py-1 text-[11px] font-medium text-ink1 hover:border-optic disabled:opacity-40"
          >
            <Play className="h-3 w-3 text-optic" />
            {triggering === sl.id ? "执行中..." : sl.label}
          </button>
        ))}
      </div>
    </section>
  );
}
