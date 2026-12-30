"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Play, Radar, Save, Search } from "lucide-react";
import type { components as ApiContractComponents } from "@pgc-ai/api-contract";
import { reviewApi } from "@/lib/reviewApi";
import { tradingAgentApi } from "@/lib/tradingAgentApi";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { FocusProgress } from "@/types/review";
import type { AdminAgentOpsConfig, AgentSlotKind } from "@/types/tradingAgent";

type AdminAgentTriggerResponse = ApiContractComponents["schemas"]["AdminAgentTriggerResponse"] & {
  note?: string;
};

const TRIGGER_SLOTS: Array<{ id: AgentSlotKind; label: string }> = [
  { id: "PREMARKET_0845", label: "08:45 盘前早报" },
  { id: "AUCTION_0926", label: "09:26 竞价核验" },
  { id: "POSTMARKET_1525", label: "15:25 账本结算" },
  { id: "POSTMARKET_1730", label: "17:30 盘后精选与同步" },
];

const TERMINAL_STATUSES = new Set(["COMPLETED", "DEGRADED", "BUDGET_CAPPED", "FAILED", "SKIPPED"]);

function formatCnClock(iso?: string | null): string {
  if (!iso) return "";
  const dt = new Date(iso);
  if (!Number.isFinite(dt.getTime())) return "";
  try {
    return new Intl.DateTimeFormat("zh-CN", {
      timeZone: "Asia/Shanghai",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    }).format(dt);
  } catch {
    return "";
  }
}

function abortError(): Error {
  const err = new Error("aborted");
  err.name = "AbortError";
  return err;
}

function waitAbortable(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal.aborted) {
      reject(abortError());
      return;
    }
    let timer: ReturnType<typeof setTimeout> | null = null;
    const onAbort = () => {
      if (timer !== null) {
        clearTimeout(timer);
        timer = null;
      }
      reject(abortError());
    };
    signal.addEventListener("abort", onAbort, { once: true });
    timer = setTimeout(() => {
      timer = null;
      signal.removeEventListener("abort", onAbort);
      resolve();
    }, ms);
  });
}

export function OpsAgentConfigCard({
  hideLegacyModels = false,
  pollIntervalMs = 2000,
  maxPollAttempts = 45,
}: {
  hideLegacyModels?: boolean;
  pollIntervalMs?: number;
  maxPollAttempts?: number;
} = {}) {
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
  const [triggerNotice, setTriggerNotice] = useState<string>("");
  const mountedRef = useRef(true);
  const pollAbortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      pollAbortRef.current?.abort();
      pollAbortRef.current = null;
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

  const reportTerminal = (
    label: string,
    status: string,
    opts: {
      kind?: string | null;
      reused?: boolean;
      offlineOnly?: boolean;
      publishedAt?: string | null;
      picksCount?: number | null;
      resultUnavailable?: boolean;
      note?: string;
    }
  ) => {
    const isReplay = opts.kind === "REPLAY";
    const pubClock = formatCnClock(opts.publishedAt);
    const segments: string[] = [];
    if (!isReplay && opts.offlineOnly) segments.push("离线规则模式（不调用在线模型）");
    if (opts.reused) segments.push("已复用同日既有批次");
    if (pubClock) segments.push(`发布 ${pubClock}`);
    if (typeof opts.picksCount === "number") segments.push(`精选 ${opts.picksCount} 只`);
    if (opts.note) segments.push(opts.note);

    if (status === "SKIPPED") {
      const desc = segments.join(" · ") || "当前槽位无需重复执行。";
      setTriggerNotice(`${label} 已跳过：${desc}`);
      pushToast({ title: `${label} 已跳过`, description: desc, tone: "info" });
      return;
    }
    if (status === "FAILED") {
      const desc = segments.join(" · ") || "任务执行失败，请核对后台日志与批次状态。";
      setTriggerNotice(`${label} ${isReplay ? "历史离线回放失败" : "执行失败"}：${desc}`);
      pushToast({
        title: `${label} ${isReplay ? "历史离线回放失败" : "执行失败"}`,
        description: desc,
        tone: "danger",
      });
      return;
    }
    if (isReplay) {
      if (opts.resultUnavailable) {
        const desc = opts.note || "该历史离线回放批次规则版本已过期或归档不可用，风险核验未就绪。";
        setTriggerNotice(`${label} 历史离线回放归档不可用：${desc}`);
        pushToast({ title: `${label} 历史离线回放归档不可用`, description: desc, tone: "warn" });
        return;
      }
      const desc = opts.note || "纯历史离线回放完成，不写入线上精选与个人同步。";
      const extra = segments.filter((s) => s !== opts.note).join(" · ");
      const fullDesc = [extra, desc].filter(Boolean).join(" · ");
      setTriggerNotice(`${label} 历史离线回放已完成：${fullDesc}`);
      pushToast({ title: `${label} 历史离线回放已完成`, description: fullDesc, tone: "info" });
      return;
    }
    if (status === "DEGRADED" || status === "BUDGET_CAPPED") {
      const fallbackDesc =
        status === "BUDGET_CAPPED"
          ? "当日额度已达上限，已切换至量化规则基准视图。"
          : "已按量化规则基准视图降级完成。";
      const desc = segments.length > 0 ? segments.join(" · ") : fallbackDesc;
      const title =
        status === "BUDGET_CAPPED"
          ? `${label} 额度达上限（规则视图）`
          : `${label} 已降级完成`;
      setTriggerNotice(`${title}：${desc}`);
      pushToast({ title, description: desc, tone: "warn" });
      return;
    }
    const title = opts.reused ? `${label} 已复用同日完成批次` : `${label} 已完成`;
    const desc =
      segments.length > 0
        ? segments.join(" · ")
        : "批次已达终态，请在复盘与精选台账核对明细数量。";
    setTriggerNotice(`${title}：${desc}`);
    pushToast({
      title,
      description: desc,
      tone: typeof opts.picksCount === "number" ? "success" : "info",
    });
  };

  const handleTrigger = async ({ id: slot, label }: (typeof TRIGGER_SLOTS)[number]) => {
    pollAbortRef.current?.abort();
    const ac = new AbortController();
    pollAbortRef.current = ac;
    setTriggering(slot);
    setTriggerNotice("");
    try {
      const raw = await tradingAgentApi.adminTriggerSlot({ slot_kind: slot });
      if (!mountedRef.current || ac.signal.aborted) return;
      const res = raw as Partial<AdminAgentTriggerResponse>;
      const status = String(res.status || "COMPLETED");
      const submitKind = res.kind ?? "AUTO";
      const submitReused = Boolean(res.reused);
      const submitOffline = Boolean(res.offline_only);
      const submitPublishedAt = res.published_at ?? null;
      const submitPicksCount = typeof res.picks_count === "number" ? res.picks_count : null;

      if (res.asynchronous && (status === "QUEUED" || status === "RUNNING")) {
        const modeTag =
          submitKind === "REPLAY"
            ? "历史离线回放"
            : submitOffline
              ? "离线规则模式"
              : "";
        const queuedMsg = submitReused
          ? `${label} 已复用同日运行中批次${modeTag ? `（${modeTag}）` : ""}，正在等待终态…`
          : `${label} 已受理排队${modeTag ? `（${modeTag}）` : ""}，正在追踪运行状态…`;
        setTriggerNotice(queuedMsg);
        if (!res.run_id) {
          pushToast({ title: `${label} 已入队`, description: "暂未返回任务编号，请稍后刷新查看。", tone: "info" });
          return;
        }
        let progress: FocusProgress = {
          run_id: res.run_id,
          trade_date: res.trade_date ?? "",
          kind: submitKind,
          status: status as FocusProgress["status"],
          offline_only: submitOffline,
          reused: submitReused,
          picks_count: submitPicksCount,
          cutoff_at: "",
          published_at: submitPublishedAt,
          note: res.note ?? "",
        };
        let attempts = 0;
        while (!TERMINAL_STATUSES.has(progress.status) && attempts < maxPollAttempts) {
          attempts += 1;
          await waitAbortable(pollIntervalMs, ac.signal);
          if (!mountedRef.current || ac.signal.aborted) return;
          progress = await reviewApi.getFocusAiRunStatus(res.run_id, { signal: ac.signal });
          if (!mountedRef.current || ac.signal.aborted) return;
          if (!TERMINAL_STATUSES.has(progress.status)) {
            setTriggerNotice(`${label} 执行中（${progress.status === "RUNNING" ? "运行中" : "排队中"}）…`);
          }
        }
        if (!TERMINAL_STATUSES.has(progress.status)) {
          setTriggerNotice(`${label} 仍在后台运行，请稍后刷新核对。`);
          pushToast({ title: `${label} 等待超时`, description: "任务仍在后台运行，请稍后核对批次记录。", tone: "warn" });
          return;
        }
        reportTerminal(label, progress.status, {
          kind: progress.kind || submitKind,
          reused: submitReused,
          offlineOnly: submitOffline || Boolean(progress.offline_only),
          publishedAt: progress.published_at ?? submitPublishedAt,
          picksCount: typeof progress.picks_count === "number" ? progress.picks_count : submitPicksCount,
          resultUnavailable:
            progress.result?.risk_status === "UNAVAILABLE" ||
            progress.result?.ai_judge?.status === "UNAVAILABLE",
          note: progress.note,
        });
        return;
      }

      reportTerminal(label, status, {
        kind: submitKind,
        reused: submitReused,
        offlineOnly: submitOffline,
        publishedAt: submitPublishedAt,
        picksCount: submitPicksCount,
        note: res.note,
      });
    } catch (err) {
      if (!mountedRef.current || ac.signal.aborted || (err instanceof Error && err.name === "AbortError")) return;
      setTriggerNotice(`${label} 执行失败，请核对任务记录后再试。`);
      pushToast({
        title: `${label} 执行失败`,
        description: "请先核对任务记录，确认执行状态后再试。",
        tone: "danger",
      });
    } finally {
      if (mountedRef.current && pollAbortRef.current === ac) {
        pollAbortRef.current = null;
        setTriggering("");
      }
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
      {triggerNotice && (
        <p role="status" className="mt-2 text-[11px] text-ink2">
          {triggerNotice}
        </p>
      )}
    </section>
  );
}
