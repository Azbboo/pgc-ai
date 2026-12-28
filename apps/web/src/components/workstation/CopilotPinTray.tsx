"use client";

import { Pin, Trash2, X } from "lucide-react";
import { isReadOnlySession, memberUserId } from "@/lib/authSession";
import {
  COPILOT_PIN_KIND_LABEL,
  MAX_COPILOT_PINS_PER_SYMBOL,
  normalizePinContextDay,
  normalizePinSymbol,
  pinBucketKey,
  useCopilotPinStore,
  type CopilotPinKind,
} from "@/stores/copilotPinStore";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { RangeMeasureResult } from "./rangeMeasureCalc";
import type { StockDiagnosisVpvrSummary } from "@/lib/stockDiagnosisMarkdown";

const KIND_TONE: Record<CopilotPinKind, string> = {
  vpvr: "border-gold/40 bg-gold/10 text-ink1",
  range: "border-optic/40 bg-optic/10 text-ink1",
  risk: "border-statusDanger/40 bg-statusDanger/10 text-ink1",
  lhb: "border-purpleWarn/40 bg-purpleWarn/10 text-ink1",
};

const KIND_TAG_TONE: Record<CopilotPinKind, string> = {
  vpvr: "text-gold",
  range: "text-optic",
  risk: "text-statusDanger",
  lhb: "text-purpleWarn",
};

export function CopilotPinTray({
  symbol,
  asOfDay,
}: {
  symbol: string;
  asOfDay?: string | null;
}) {
  const symKey = normalizePinSymbol(symbol);
  const contextDay = normalizePinContextDay(asOfDay);
  const bucket = pinBucketKey(symKey, contextDay);
  const hidden = useTerminalStore(
    (s) => s.privacyMode || s.hideSymbols || s.hideResearch
  );
  const pins = useCopilotPinStore((s) => (bucket ? s.byBucket[bucket] : undefined));
  const unpinItem = useCopilotPinStore((s) => s.unpinItem);
  const clearSymbol = useCopilotPinStore((s) => s.clearSymbol);

  if (hidden || !symKey || !pins || pins.length === 0) return null;

  return (
    <section
      aria-label="已挂载盘面事实"
      data-testid="copilot-pin-tray"
      data-pin-symbol={symKey}
      data-pin-context-day={contextDay}
      className="mb-2 rounded-lg border border-hairline bg-subtle/60 px-2.5 py-2 text-xs"
    >
      <div className="mb-1.5 flex items-center justify-between gap-2">
        <span className="flex items-center gap-1 text-[11px] font-semibold text-ink1">
          <Pin size={12} className="shrink-0 text-optic" aria-hidden="true" />
          <span>已挂载事实</span>
          {contextDay !== "live" && (
            <span className="font-mono-num rounded bg-panel px-1 py-0.5 text-[10px] text-gold">
              {contextDay}
            </span>
          )}
          <span className="font-mono-num text-[10px] text-ink2">
            {pins.length}/{MAX_COPILOT_PINS_PER_SYMBOL}
          </span>
        </span>
        <button
          type="button"
          data-testid="copilot-pin-clear"
          onClick={() => clearSymbol(symKey, contextDay)}
          title="清空当前标的已挂载事实"
          className="inline-flex items-center gap-1 rounded-subtle px-1.5 py-0.5 text-[11px] text-ink2 transition-colors hover:bg-panel hover:text-ink1"
        >
          <Trash2 size={11} aria-hidden="true" />
          清空
        </button>
      </div>

      <div className="flex flex-wrap gap-1.5">
        {pins.map((pin) => (
          <div
            key={`${pin.kind}-${pin.id}`}
            data-testid={`copilot-pin-chip-${pin.kind}-${pin.id}`}
            data-pin-kind={pin.kind}
            title={pin.factText}
            className={`inline-flex max-w-full items-center gap-1 rounded-subtle border px-1.5 py-0.5 text-[11px] leading-4 ${KIND_TONE[pin.kind]}`}
          >
            <span className={`shrink-0 font-semibold ${KIND_TAG_TONE[pin.kind]}`}>
              {COPILOT_PIN_KIND_LABEL[pin.kind]}
            </span>
            <span className="max-w-[160px] truncate">{pin.label}</span>
            <button
              type="button"
              data-testid={`copilot-pin-remove-${pin.id}`}
              aria-label={`移除 ${pin.label}`}
              title={`移除 ${pin.label}`}
              onClick={() => unpinItem(symKey, pin.kind, pin.id, contextDay)}
              className="ml-0.5 shrink-0 rounded p-0.5 text-ink2 transition-colors hover:bg-panel hover:text-ink1"
            >
              <X size={11} />
            </button>
          </div>
        ))}
      </div>
    </section>
  );
}

export function ChartFactPinBar({
  symbol,
  showChip,
  getVpvr,
  measureResult,
}: {
  symbol: string;
  showChip: boolean;
  getVpvr: () => StockDiagnosisVpvrSummary | null;
  measureResult: RangeMeasureResult | null;
}) {
  const symKey = normalizePinSymbol(symbol);
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch);
  const pushToast = useTerminalStore((s) => s.pushToast);
  const authUser = useAuthStore((s) => s.authUser);
  const accessToken = useAuthStore((s) => s.accessToken);
  const readOnly = isReadOnlySession(authUser, accessToken);
  const bucket = pinBucketKey(symKey);
  const pins = useCopilotPinStore((s) => (bucket ? s.byBucket[bucket] : undefined));

  if (hidden || !symKey || (!showChip && !measureResult)) return null;

  const vpvrPinned = Boolean(pins?.some((p) => p.kind === "vpvr" && p.id === "vpvr"));
  const rangePinId = measureResult ? `range-${measureResult.startIso}-${measureResult.endIso}` : "";
  const rangePinned = Boolean(rangePinId && pins?.some((p) => p.kind === "range" && p.id === rangePinId));

  const toggle = (kind: "vpvr" | "range") => {
    if (readOnly) {
      pushToast({ title: "登录个人账户后可钉选盘面事实至参谋", tone: "info" });
      return;
    }
    const store = useCopilotPinStore.getState();
    const ownerKey = memberUserId(authUser, accessToken) || null;
    if (kind === "vpvr") {
      if (vpvrPinned) return store.unpinItem(symKey, "vpvr", "vpvr");
      const vp = getVpvr();
      if (!vp) return pushToast({ title: "当前暂无有效可见区间筹码数据", tone: "info" });
      const res = store.pinItem(
        {
          id: "vpvr",
          symbol: symKey,
          kind: "vpvr",
          label: `筹码 · 获利${vp.profitRatioPct.toFixed(0)}%`,
          factText: `可见筹码主峰¥${vp.pocPrice.toFixed(2)}，均成本¥${vp.avgCost.toFixed(2)}，获利盘${vp.profitRatioPct.toFixed(1)}%`,
        },
        { ownerKey }
      );
      if (!res.ok && res.reason === "limit") pushToast({ title: "单个标的最多钉选 4 项事实，请先移除旧项", tone: "warn" });
      else if (res.ok) pushToast({ title: "已将筹码分布钉选至 AI 参谋", tone: "success" });
      return;
    }
    if (!measureResult) return;
    if (rangePinned) return store.unpinItem(symKey, "range", rangePinId);
    const pctStr =
      measureResult.deltaPct !== null
        ? `${measureResult.deltaPct >= 0 ? "+" : ""}${measureResult.deltaPct.toFixed(2)}%`
        : "—";
    const res = store.pinItem(
      {
        id: rangePinId,
        symbol: symKey,
        kind: "range",
        label: `测距 ${pctStr}`,
        factText: `${measureResult.startIso}~${measureResult.endIso}(${measureResult.barCountLabel}) 涨跌${pctStr}，最大回撤${measureResult.maxDrawdownPct.toFixed(2)}%`,
      },
      { ownerKey }
    );
    if (!res.ok && res.reason === "limit") pushToast({ title: "单个标的最多钉选 4 项事实，请先移除旧项", tone: "warn" });
    else if (res.ok) pushToast({ title: "已将区间测距钉选至 AI 参谋", tone: "success" });
  };

  return (
    <div
      data-testid="chart-fact-pin-bar"
      className="flex shrink-0 flex-wrap items-center gap-1.5 border-t border-hairline bg-panel/85 px-3 py-1 text-[11px]"
    >
      <span className="text-ink2">参谋事实:</span>
      {showChip && (
        <button
          type="button"
          data-testid="pin-vpvr-btn"
          aria-pressed={vpvrPinned}
          disabled={readOnly}
          title={readOnly ? "登录个人账户后可钉选筹码事实" : "将可见区间筹码分布钉选至 AI 参谋"}
          onClick={() => toggle("vpvr")}
          className={`inline-flex items-center gap-1 rounded-subtle border px-1.5 py-0.5 font-semibold transition-colors disabled:opacity-45 ${
            vpvrPinned
              ? "border-gold/55 bg-gold/15 text-gold"
              : "border-hairline bg-subtle text-ink1 hover:border-optic hover:text-optic"
          }`}
        >
          <Pin size={11} />
          {vpvrPinned ? "已钉选筹码" : "钉选筹码"}
        </button>
      )}
      {measureResult && (
        <button
          type="button"
          data-testid="pin-range-btn"
          aria-pressed={rangePinned}
          disabled={readOnly}
          title={readOnly ? "登录个人账户后可钉选测距事实" : "将当前区间测距结果钉选至 AI 参谋"}
          onClick={() => toggle("range")}
          className={`inline-flex items-center gap-1 rounded-subtle border px-1.5 py-0.5 font-semibold transition-colors disabled:opacity-45 ${
            rangePinned
              ? "border-optic/55 bg-optic/15 text-optic"
              : "border-hairline bg-subtle text-ink1 hover:border-optic hover:text-optic"
          }`}
        >
          <Pin size={11} />
          {rangePinned ? "已钉选测距" : "钉选测距"}
        </button>
      )}
    </div>
  );
}
