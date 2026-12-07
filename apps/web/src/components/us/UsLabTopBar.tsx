"use client";

import Link from "next/link";
import { Activity, ArrowLeft, BookmarkPlus, BookPlus, Trash2 } from "lucide-react";
import type { ApiUsStrategyItem } from "@pgc-ai/api-contract";
import { US_STRATEGY_PRESETS, type UsStrategyPresetId } from "@/lib/usLabHelpers";
import { fmtUsd } from "@/lib/usOptionsHelpers";

interface UsLabTopBarProps {
  underlying: string;
  universeSymbols: string[];
  onSelectUnderlying: (sym: string) => void;
  baseSpot: number;
  quoteDelayed: boolean;
  quoteDelayMins: number;
  preset: UsStrategyPresetId;
  onSelectPreset: (p: UsStrategyPresetId) => void;
  strategies: ApiUsStrategyItem[];
  selectedStrategyId: string;
  onLoadTemplate: (id: string) => void;
  onOpenSaveTemplate: () => void;
  onOpenDeleteTemplate: () => void;
  onRecordToLedger: () => void;
  recordingBusy: boolean;
  legsCount: number;
  onBackToOptions: () => void;
}

export function UsLabTopBar({
  underlying,
  universeSymbols,
  onSelectUnderlying,
  baseSpot,
  quoteDelayed,
  quoteDelayMins,
  preset,
  onSelectPreset,
  strategies,
  selectedStrategyId,
  onLoadTemplate,
  onOpenSaveTemplate,
  onOpenDeleteTemplate,
  onRecordToLedger,
  recordingBusy,
  legsCount,
  onBackToOptions,
}: UsLabTopBarProps) {
  return (
    <div className="panel-card flex shrink-0 flex-wrap items-center justify-between gap-2 px-3 py-2">
      <div className="flex flex-wrap items-center gap-2">
        <Activity className="h-4 w-4 text-gold" />
        <h1 className="text-sm font-bold text-ink1">期权盈亏推演沙盘</h1>
        <select
          aria-label="沙盘标的"
          value={underlying}
          onChange={(e) => onSelectUnderlying(e.target.value)}
          className="font-mono-num rounded border border-hairline bg-subtle px-2 py-1 text-xs font-bold text-ink1 outline-none focus:border-optic"
        >
          {universeSymbols.map((sym) => (
            <option key={sym} value={sym}>
              {sym}
            </option>
          ))}
        </select>
        <span className="font-mono-num text-xs font-semibold text-gold">
          现价 {fmtUsd(baseSpot)}
        </span>
        <span
          className={`rounded border px-1.5 py-0.5 text-[10px] font-medium ${
            quoteDelayed
              ? "border-gold/45 bg-gold/10 text-gold"
              : "border-optic/45 bg-optic/10 text-optic"
          }`}
        >
          {quoteDelayed ? `${quoteDelayMins}分钟延迟` : "实时行情"}
        </span>

        <div className="hidden items-center gap-1 rounded border border-hairline bg-subtle/60 p-0.5 xl:flex">
          {US_STRATEGY_PRESETS.map((p) => (
            <button
              key={p.id}
              type="button"
              onClick={() => onSelectPreset(p.id)}
              className={`rounded px-2 py-0.5 text-[10.5px] font-medium transition-colors ${
                preset === p.id
                  ? "bg-panel font-semibold text-optic shadow-sm"
                  : "text-ink2 hover:text-ink1"
              }`}
            >
              {p.label}
            </button>
          ))}
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-1.5">
        <select
          aria-label="已保存策略模板"
          value={selectedStrategyId}
          onChange={(e) => onLoadTemplate(e.target.value)}
          className="max-w-[150px] rounded border border-hairline bg-subtle px-2 py-1 text-[11px] text-ink1 outline-none focus:border-optic"
        >
          <option value="">我的策略模板 ({strategies.length})</option>
          {strategies.map((s) => (
            <option key={s.strategy_id} value={s.strategy_id}>
              {s.underlying} · {s.strategy_name}
            </option>
          ))}
        </select>
        <button
          type="button"
          onClick={onOpenSaveTemplate}
          className="inline-flex items-center gap-1 rounded border border-hairline bg-subtle px-2 py-1 text-[11px] text-ink1 hover:border-optic"
        >
          <BookmarkPlus className="h-3 w-3 text-optic" />
          保存模板
        </button>
        {selectedStrategyId && (
          <button
            type="button"
            onClick={onOpenDeleteTemplate}
            title="删除选中模板"
            className="rounded border border-hairline bg-subtle p-1 text-ink2 hover:border-up hover:text-up"
          >
            <Trash2 className="h-3.5 w-3.5" />
          </button>
        )}
        <button
          type="button"
          disabled={recordingBusy || legsCount === 0}
          onClick={onRecordToLedger}
          className="inline-flex items-center gap-1 rounded-md bg-gold px-2.5 py-1 text-[11px] font-bold text-slate-950 hover:opacity-90 disabled:opacity-50"
        >
          <BookPlus className="h-3.5 w-3.5" />
          {recordingBusy ? "记账中..." : "记入模拟账本"}
        </button>
        <Link
          href="/us/options"
          onClick={onBackToOptions}
          className="inline-flex items-center gap-1 rounded border border-hairline bg-subtle px-2 py-1 text-[11px] text-ink1 hover:border-optic"
        >
          <ArrowLeft className="h-3 w-3" />
          返回工作台
        </Link>
      </div>
    </div>
  );
}
