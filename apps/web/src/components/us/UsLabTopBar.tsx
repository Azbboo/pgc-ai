"use client";

import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { LabNumber } from "./LabNumber";
import { composing } from "@/lib/composition";
import Link from "next/link";
import { Activity, ArrowLeft, BookmarkPlus, BookPlus, Trash2 } from "lucide-react";
import type { ApiUsStrategyItem } from "@pgc-ai/api-contract";
import { US_STRATEGY_PRESETS, type UsStrategyPresetId } from "@/lib/usLabHelpers";
import { fmtUsd } from "@/lib/usOptionsHelpers";

interface UsLabTopBarProps {
  compare: React.ReactNode;
  underlying: string;
  universeSymbols: string[];
  onSelectUnderlying: (sym: string) => void;
  baseSpot: number;
  quoteLabel: string | null;
  onChangeAssumption: (spot: number) => void;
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
  compare,
  underlying,
  universeSymbols,
  onSelectUnderlying,
  baseSpot,
  quoteLabel,
  onChangeAssumption,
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
    <div className="flex min-h-10 shrink-0 flex-wrap items-center justify-between gap-2 rounded-subtle border border-hairline bg-panel px-3 py-1 [&_button]:h-8">
      <div className="flex flex-wrap items-center gap-2">
        <Activity className="h-[18px] w-[18px] text-optic" />
        <h1 className="sr-only">策略沙盘</h1>
        <PrecisionSelect
          variant="compact"
          aria-label="沙盘标的"
          value={underlying}
          className="font-bold"
          onChange={onSelectUnderlying}
          options={universeSymbols.map((sym) => [sym, sym] as const)}
        />
        {quoteLabel ? (
          <span className="font-mono-num text-xs font-semibold">
            {baseSpot > 0 && fmtUsd(baseSpot)} <span className="font-normal text-ink2">{quoteLabel}</span>
          </span>
        ) : (
          <label className="inline-flex items-center gap-2 text-gold">
            假设价格
            <span className="font-mono-num flex h-8 items-center rounded-subtle border border-hairline bg-rail px-2 transition-[border-color,box-shadow] focus-within:border-optic focus-within:ring-2 focus-within:ring-optic/15">
              $
              <LabNumber
                key={underlying}
                aria-label="假设标的基准价"
                min="0.01"
                step="0.01"
                placeholder="待填写"
                inputMode="decimal"
                value={baseSpot}
                onValue={onChangeAssumption}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !composing(e.nativeEvent)) e.currentTarget.blur();
                }}
                className="w-24 min-w-0 bg-transparent pl-1 outline-none"
              />
            </span>
          </label>
        )}

        <PrecisionSelect<UsStrategyPresetId>
          variant="compact"
          aria-label="策略组合预设"
          value={preset}
          onChange={onSelectPreset}
          options={US_STRATEGY_PRESETS.map((p) => [p.id, `预设：${p.label}`] as const)}
        />
        <PrecisionSelect
          variant="compact"
          aria-label="已保存策略模板"
          value={selectedStrategyId}
          className="max-w-[150px]"
          onChange={onLoadTemplate}
          options={[
            ["", `我的策略模板 (${strategies.length})`],
            ...strategies.map((s) => [s.strategy_id, `${s.underlying} · ${s.strategy_name}`] as const),
          ]}
        />
      </div>

      <div className="flex flex-wrap items-center gap-1.5">
        {compare}
        <button
          type="button"
          onClick={onOpenSaveTemplate}
          disabled={!legsCount}
          className="inline-flex items-center gap-1 rounded-subtle border border-hairline bg-rail px-2 py-1 text-xs text-ink1 hover:border-optic"
        >
          <BookmarkPlus className="h-3 w-3 text-optic" />
          保存模板
        </button>
        {selectedStrategyId && (
          <button
            type="button"
            onClick={onOpenDeleteTemplate}
            title="删除选中模板"
            className="rounded-subtle border border-hairline bg-rail p-1 text-ink2 hover:border-up hover:text-up"
          >
            <Trash2 className="h-3.5 w-3.5" />
          </button>
        )}
        <button
          type="button"
          disabled={recordingBusy || legsCount === 0}
          onClick={onRecordToLedger}
          className="inline-flex items-center gap-1 rounded-subtle bg-optic px-2.5 py-1 text-xs font-bold text-[var(--control-ink)] hover:opacity-90 disabled:opacity-50"
        >
          <BookPlus className="h-3.5 w-3.5" />
          {recordingBusy ? "记账中..." : "记入模拟账本"}
        </button>
        <Link
          href="/us/options"
          onClick={onBackToOptions}
          className="inline-flex h-8 items-center gap-1 rounded-subtle px-2 text-xs text-ink2 hover:bg-subtle hover:text-ink1"
        >
          <ArrowLeft className="h-3 w-3" />
          期权看盘
        </Link>
      </div>
    </div>
  );
}
