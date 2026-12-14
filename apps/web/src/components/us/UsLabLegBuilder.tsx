"use client";

import { contractInputs } from "@/lib/usContractInputs";
import { Plus, Trash2 } from "lucide-react";
import type { ApiUsExpirationItem, ApiUsOptionContractItem } from "@pgc-ai/api-contract";
import type { EditableLabLeg } from "@/lib/usLabHelpers";
import { fmtUsd } from "@/lib/usOptionsHelpers";
import { expiryText } from "./usSession";
import { LabNumber } from "./LabNumber";
import { OptionTermTooltip } from "./OptionTermTooltip";

interface UsLabLegBuilderProps {
  today: string;
  legs: EditableLabLeg[];
  expirations: ApiUsExpirationItem[];
  activeExpiration: string;
  setActiveExpiration: (exp: string) => void;
  chainContracts: ApiUsOptionContractItem[];
  onAddLeg: () => void;
  onAddFromChain: (occ: string) => void;
  onUpdateLeg: (id: string, patch: Partial<EditableLabLeg>) => void;
  onRemoveLeg: (id: string) => void;
}

export function UsLabLegBuilder({
  today,
  legs,
  expirations,
  activeExpiration,
  setActiveExpiration,
  chainContracts,
  onAddLeg,
  onAddFromChain,
  onUpdateLeg,
  onRemoveLeg,
}: UsLabLegBuilderProps) {
  return (
    <div className="flex max-h-[480px] flex-col overflow-hidden lg:h-full lg:max-h-none">
      <div className="flex min-h-12 shrink-0 flex-wrap items-center justify-between gap-2 px-3 pt-3">
        <div className="flex items-center gap-2">
          <span className="text-sm font-semibold text-ink1">组合合约 <span className="font-mono-num ml-1 text-xs text-ink2">{legs.length}</span></span>
          {expirations.length > 0 && (
            <select
              aria-label="基准到期日"
              value={activeExpiration}
              onChange={(e) => setActiveExpiration(e.target.value)}
              className="font-mono-num rounded-[5px] bg-subtle px-1.5 py-0.5 text-xs text-ink1 outline-none"
            >
              {expirations.map((exp) => (
                <option key={exp.expiration} value={exp.expiration}>
                  {exp.expiration} ({exp.dte} 天)
                </option>
              ))}
            </select>
          )}
        </div>
        <div className="flex items-center gap-1.5">
          {chainContracts.length > 0 && (
            <select
              aria-label="从期权链添加合约"
              value=""
              onChange={(e) => {
                if (e.target.value) onAddFromChain(e.target.value);
              }}
              className="font-mono-num max-w-[165px] rounded-[5px] bg-subtle px-1.5 py-0.5 text-xs text-ink2 outline-none"
            >
              <option value="">+ 从期权链选合约</option>
              {chainContracts.map((c) => {
                const inputs = contractInputs(c);
                return (
                  <option key={c.occ_symbol} disabled={!inputs} value={c.occ_symbol}>
                    {c.option_type === "call" ? "C" : "P"} {c.strike} · {inputs ? fmtUsd(inputs.entry_price) : "缺报价"}
                  </option>
                );
              })}
            </select>
          )}
          <button
            type="button"
            onClick={onAddLeg}
            className="inline-flex h-8 items-center gap-1 rounded-[5px] bg-optic/10 px-2 text-xs font-semibold text-optic hover:bg-optic hover:text-[var(--control-ink)]"
          >
            <Plus className="h-3 w-3" />
            新增合约
          </button>
        </div>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-3 text-xs [&_select]:h-8 [&_input]:h-8 max-sm:[&_select]:h-10 max-sm:[&_input]:h-10">
        {legs.map((leg, idx) => (
          <fieldset key={leg.id} className="grid min-w-0 grid-cols-4 gap-2 py-3 [&_input]:w-full [&_select]:w-full [&_input]:min-w-0 [&_label]:min-w-0">
            <legend className="sr-only">第 {idx + 1} 条合约</legend>
            <div className="font-mono-num col-span-full flex flex-wrap items-center justify-between gap-1 text-[11px] text-ink2">
              <span>{leg.occ_symbol || "手填合约"}</span>
              <span className={leg.dte === 0 ? "text-gold" : ""}>{leg.expiration ? expiryText(leg.expiration, today) : "到期日待填"}</span>
              <button
                type="button"
                aria-label={`删除第 ${idx + 1} 条合约`}
                disabled={legs.length <= 1}
                onClick={() => onRemoveLeg(leg.id)}
                className="rounded-[5px] p-2 text-ink2 hover:bg-subtle hover:text-statusDanger disabled:opacity-30"
              >
                <Trash2 className="h-4 w-4" />
              </button>
            </div>
            {!leg.assumed && leg.reference && <div className="col-span-full -mt-1 text-[11px] text-ink2">{leg.reference.label}</div>}
            <label>
              <span className="mb-1 block text-ink2">方向{leg.assumed && <span className="ml-1 text-gold">假设</span>}</span>
              <select
                aria-label="买卖方向"
                value={leg.side}
                onChange={(e) =>
                  onUpdateLeg(leg.id, { side: e.target.value === "SELL" ? "SELL" : "BUY" })
                }
                className={`rounded-[5px] bg-subtle px-1 py-0.5 font-bold outline-none ${
                  leg.side === "BUY" ? "text-up" : "text-down"
                }`}
              >
                <option value="BUY">买入</option>
                <option value="SELL">卖出</option>
              </select>
            </label>
            <label>
              <span className="mb-1 block text-ink2">类型</span>
              <select
                aria-label="期权类型"
                value={leg.option_type}
                onChange={(e) =>
                  onUpdateLeg(leg.id, {
                    option_type: e.target.value === "put" ? "put" : "call",
                  })
                }
                className="font-mono-num rounded-[5px] bg-subtle px-1 py-0.5 text-ink1 outline-none"
              >
                <option value="call">Call</option>
                <option value="put">Put</option>
              </select>
            </label>
            <label className="col-span-2">
              <span className="mb-1 block text-ink2">到期日</span>
              <input
                aria-label="到期日"
                type="date"
                value={leg.expiration}
                onChange={(e) =>
                  onUpdateLeg(leg.id, { expiration: e.target.value })
                }
                className="font-mono-num rounded-[5px] bg-subtle px-1 py-0.5 text-ink1 outline-none focus-visible:ring-1 focus-visible:ring-optic"
              />
            </label>
            <label>
              <span className="mb-1 block text-ink2">行权价</span>
              <LabNumber
                aria-label="行权价" min="0.5" step="0.001"
                value={leg.strike}
                onValue={strike => onUpdateLeg(leg.id, { strike })}
                className="font-mono-num rounded-[5px] bg-subtle px-1 py-0.5 text-right text-ink1 outline-none focus-visible:ring-1 focus-visible:ring-optic"
              />
            </label>
            <label>
              <span className="mb-1 block text-ink2">张数</span>
              <LabNumber
                aria-label="张数" min="1" max="10000" step="1" inputMode="numeric"
                value={leg.contracts}
                onValue={contracts => onUpdateLeg(leg.id, { contracts })}
                className="font-mono-num rounded-[5px] bg-subtle px-1 py-0.5 text-right text-ink1 outline-none focus-visible:ring-1 focus-visible:ring-optic"
              />
            </label>
            <label>
              <span className="mb-1 block text-ink2">入场价 ($)</span>
              <LabNumber
                aria-label="入场价 ($)" min="0.01" step="0.01"
                value={leg.entry_price}
                onValue={entry_price => onUpdateLeg(leg.id, { entry_price })}
                className="font-mono-num rounded-[5px] bg-subtle px-1 py-0.5 text-right text-gold outline-none focus-visible:ring-1 focus-visible:ring-optic"
              />
            </label>
            <label>
              <span className="mb-1 block text-ink2"><OptionTermTooltip term="IV" /> (%)</span>
              <LabNumber
                aria-label="IV (%)" min="1" max="500" step="0.01"
                value={+(leg.iv * 100).toFixed(6)}
                onValue={pct => onUpdateLeg(leg.id, { iv: pct / 100 })}
                className="font-mono-num rounded-[5px] bg-subtle px-1 py-0.5 text-right text-optic outline-none focus-visible:ring-1 focus-visible:ring-optic"
              />
            </label>
          </fieldset>
        ))}
      </div>
    </div>
  );
}
