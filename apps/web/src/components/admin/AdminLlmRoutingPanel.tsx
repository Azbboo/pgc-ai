"use client";

import { ArrowDown, ArrowUp, X } from "lucide-react";
import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { readable } from "@/components/advisor/advisorTypes";
import { hasKey, move, type Draft } from "./adminLlmDraft";

const scenes = [
  ["fast", "默认 / 快速问答"],
  ["reasoning", "深度思考与会诊"],
  ["brief", "每日战报与复盘"],
] as const;

export function OrderButtons({ name, index, count, change }: {
  name: string; index: number; count: number; change: (offset: number) => void;
}) {
  return (
    <div className="inline-flex shrink-0 gap-0.5">
      <button type="button" aria-label={"上移" + name} disabled={index === 0} onClick={() => change(-1)}
        className="rounded p-1.5 hover:bg-subtle disabled:opacity-30"><ArrowUp size={14} /></button>
      <button type="button" aria-label={"下移" + name} disabled={index === count - 1} onClick={() => change(1)}
        className="rounded p-1.5 hover:bg-subtle disabled:opacity-30"><ArrowDown size={14} /></button>
    </div>
  );
}

export function AdminLlmRoutingPanel({ draft, update }: { draft: Draft; update: (draft: Draft) => void }) {
  const { profiles, scene_bindings: bindings, fallback_order: order } = draft;
  const options = profiles.map((p) => ({
    value: p.id,
    label: readable(p.display_name) + (p.enabled === false ? "（已停用）" : !hasKey(p) ? "（缺密钥）" : ""),
    disabled: p.enabled === false || !hasKey(p),
  }));
  const additions = options.filter((o) => !o.disabled && !order.includes(o.value));
  const setOrder = (fallback_order: string[]) => update({ ...draft, fallback_order });
  return (
    <section className="space-y-3 border-t border-hairline pt-4">
      <h3 className="text-[13px] font-semibold">按场景使用模型</h3>
      <div className="grid gap-3 md:grid-cols-3">
        {scenes.map(([key, name]) => (
          <div key={key} className="min-w-0">
            <label htmlFor={"scene-" + key} className="mb-1.5 block text-ink2">{name}</label>
            <PrecisionSelect<string> id={"scene-" + key} aria-label={name} variant="field"
              options={[{ value: "", label: "自动选择" }, ...options]}
              value={bindings[key] ?? ""} onChange={(id) => update({ ...draft, scene_bindings: { ...bindings, [key]: id } })} />
          </div>
        ))}
      </div>
      <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
        <div>
          <h3 className="text-[13px] font-semibold">备援容灾顺序</h3>
          <p className="mt-1 text-ink2">请求超时或异常时，按顺序自动接管。回答开始后不再切换。</p>
        </div>
        <div className="w-full sm:w-52">
          <PrecisionSelect<string> aria-label="添加备援模型" variant="field" value="" options={additions}
            placeholder={additions.length ? "添加备援模型" : "暂无可添加的模型"}
            onChange={(id) => setOrder([...order, id])} />
        </div>
      </div>
      <ol className="divide-y divide-hairline">
        {order.map((id, index) => {
          const label = options.find((o) => o.value === id)?.label ?? "模型已移除";
          return (
            <li key={id} className="flex items-center gap-3 py-1.5">
              <span className="font-mono-num text-ink2">{index + 1}</span>
              <span className="min-w-0 flex-1 truncate">{label}</span>
              <OrderButtons name={"备援模型" + label} index={index} count={order.length}
                change={(offset) => setOrder(move(order, index, offset))} />
              <button type="button" className="rounded p-1.5 hover:bg-subtle" aria-label={"移除备援模型" + label}
                onClick={() => setOrder(order.filter((v) => v !== id))}><X size={14} /></button>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
