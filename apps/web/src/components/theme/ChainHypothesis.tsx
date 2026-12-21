import { useState } from "react";
import type { Relation } from "./decisionFacts";

const scenarios = ["需求增加", "需求减弱", "成本上升"] as const;
const prompts: Record<string, [string, string, string]> = {
  UPSTREAM: [
    "材料用量可能增加，核对供货份额和在手订单。",
    "采购可能放缓，跟踪库存和出货量。",
    "原料涨价可能推高下游成本，核对采购合同与调价周期。",
  ],
  COMPONENT: [
    "部件订单可能增加，核对产品适配、客户认证和交付节奏。",
    "排产可能下降，核对客户库存和订单取消情况。",
    "部件成本可能挤压整机利润，核对定价权和替代供应。",
  ],
  EQUIPMENT: [
    "扩产可能带来设备需求，核对招标、交付与验收。",
    "扩产计划可能延期，核对在手订单和资本开支。",
    "投资回收周期可能延长，核对采购预算及设备报价。",
  ],
  DOWNSTREAM: [
    "终端需求可能带动上游采购，核对付费客户和实际使用量。",
    "采购意愿可能减弱，核对续约和使用量。",
    "成本能否转嫁取决于售价和需求，核对合同和毛利率。",
  ],
};
const neutral = [
  "核对新增需求是否覆盖这个环节。",
  "核对需求走弱是否传到这个环节。",
  "核对价格、成本和议价能力。",
];

export function ChainHypothesis({ path }: { path: NonNullable<Relation["path"]> }) {
  const [scenario, setScenario] = useState(0);
  const fromChild = path.stage === "DOWNSTREAM" ? scenario !== 2 : scenario === 2;
  const [start, end] = fromChild ? [path.child, path.parent] : [path.parent, path.child];
  return (
    <details className="mt-2 rounded-subtle bg-gold/[.06] px-3 py-2">
      <summary className="cursor-pointer text-[11px] leading-5 text-gold">
        推测 · {path.child}可能属于{path.parent}的{path.tier}环节
      </summary>
      <div className="mt-2 flex flex-wrap gap-x-3 text-[11px] text-ink2" role="group" aria-label="传导假设">
        {scenarios.map((name, i) => (
          <button
            key={name}
            type="button"
            aria-pressed={scenario === i}
            className="min-h-8 aria-pressed:font-semibold aria-pressed:text-gold"
            onClick={() => setScenario(i)}
          >
            {name}
          </button>
        ))}
      </div>
      <div aria-live="polite" className="space-y-1 text-[11px] leading-5">
        <p>
          假设{start}
          {scenarios[scenario]}，{end}可能受到间接影响。
        </p>
        <p>{(prompts[path.stage] ?? neutral)[scenario]}</p>
        <p className="text-ink2">仅据名称匹配环节，尚无供货或受益证明。</p>
      </div>
    </details>
  );
}
