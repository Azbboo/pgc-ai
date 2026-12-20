"use client";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import type { ChatModelOption } from "@/lib/chatModelsApi";
import { readable, lenses, type AdvisorLens, type AdvisorPrivateBadge } from "./advisorTypes";

// Existing installations may still have the original preset labels.
const legacyLabels = new Map([
  ["DeepSeek", "极速问答"], ["通义千问", "通用研判"], ["智谱", "深度推演"], ["Kimi", "长文复盘"],
  ["Anthropic 官方", "深度会诊"], ["Google Gemini", "多模态分析"], ["本地服务", "本地模型"],
]);

const names = {
  actual: "持仓",
  paper: "模拟仓",
  plan: "今日预案",
  risk_slots: "风险簿",
  rules: "提醒",
  notes: "论点",
  memories: "记忆",
  lessons: "习惯",
};
export function AdvisorControlStrip({
  lens,
  onLens,
  deepConsult,
  onDeep,
  authenticated,
  modelId = "auto",
  onModelChange,
  modelOptions = [],
  badges = [],
  disabled,
}: {
  lens: AdvisorLens;
  onLens: (value: AdvisorLens) => void;
  deepConsult: boolean;
  onDeep: (value: boolean) => void;
  authenticated: boolean;
  modelId?: string;
  onModelChange?: (id: string) => void;
  modelOptions?: ChatModelOption[];
  badges?: AdvisorPrivateBadge[];
  disabled?: boolean;
}) {
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch);
  const labels = badges
    .map((key) => names[key])
    .filter(Boolean)
    .join(" · ");
  return (
    <div className="shrink-0 space-y-1 border-b border-hairline bg-panel px-3 py-1.5 text-xs text-ink1">
      <div role="group" aria-label="研判视角" className="grid grid-cols-4 gap-0.5 rounded-full bg-subtle p-0.5">
        {(Object.keys(lenses) as AdvisorLens[]).map((key) => (
          <button
            key={key}
            type="button"
            disabled={disabled}
            title={lenses[key][1]}
            aria-pressed={key === lens}
            onClick={() => onLens(key)}
            className="min-w-0 whitespace-nowrap rounded-full py-1 leading-5 hover:bg-panel aria-pressed:bg-optic aria-pressed:font-semibold aria-pressed:text-[var(--control-ink)]"
          >
            {lenses[key][0]}
          </button>
        ))}
      </div>
      <div className="flex min-w-0 items-center gap-2">
        <button
          role="switch"
          type="button"
          aria-checked={deepConsult}
          disabled={disabled}
          title="多空双方独立核验后，由主裁综合判定，耗时较长"
          onClick={() => onDeep(!deepConsult)}
          className="inline-flex shrink-0 items-center gap-1.5 py-1"
        >
          <span
            aria-hidden
            className={
              "flex w-6 rounded-full border border-hairline p-0.5 " +
              (deepConsult ? "justify-end bg-optic" : "bg-subtle")
            }
          >
            <span className={"size-2.5 rounded-full " + (deepConsult ? "bg-[var(--control-ink)]" : "bg-ink2")} />
          </span>
          深度多空会诊
        </button>
        {authenticated && onModelChange && (
          <div className="ml-auto min-w-0 max-w-[60%] flex-1">
            <PrecisionSelect<string>
              aria-label="选择研究模型"
              variant="compact"
              size="xs"
              className="w-full"
              disabled={disabled}
              value={modelOptions.some((option) => option.id === modelId) ? modelId : "auto"}
              onChange={onModelChange}
              options={[
                { value: "auto", label: "自动路由", hint: "按场景" },
                ...modelOptions.map((m) => ({ value: m.id, label: legacyLabels.get(m.label) ?? readable(m.label), hint: m.scenes.join(" · ") })),
              ]}
            />
          </div>
        )}
      </div>
      {authenticated && !hidden && labels && (
        <span title={"仅本人可见 · " + labels} className="block min-w-0 truncate text-[11px] text-ink2">
          已接入{labels}
        </span>
      )}
    </div>
  );
}
