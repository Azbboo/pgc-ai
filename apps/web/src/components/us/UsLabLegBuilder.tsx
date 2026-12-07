"use client";

import { Plus, Trash2 } from "lucide-react";
import type { ApiUsExpirationItem, ApiUsOptionContractItem } from "@pgc-ai/api-contract";
import type { EditableLabLeg } from "@/lib/usLabHelpers";
import { fmtUsd } from "@/lib/usOptionsHelpers";
import { OptionTermTooltip } from "./OptionTermTooltip";

interface UsLabLegBuilderProps {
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
    <div className="panel-card flex h-[195px] shrink-0 flex-col overflow-hidden p-2">
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 pb-1.5">
        <div className="flex items-center gap-2">
          <span className="font-bold text-ink1">组合合约腿 ({legs.length})</span>
          {expirations.length > 0 && (
            <select
              aria-label="基准到期日"
              value={activeExpiration}
              onChange={(e) => setActiveExpiration(e.target.value)}
              className="font-mono-num rounded border border-hairline bg-subtle px-1.5 py-0.5 text-[10.5px] text-ink1 outline-none"
            >
              {expirations.map((exp) => (
                <option key={exp.expiration} value={exp.expiration}>
                  {exp.expiration} ({exp.dte}d)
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
              className="font-mono-num max-w-[165px] rounded border border-hairline bg-subtle px-1.5 py-0.5 text-[10.5px] text-ink2 outline-none"
            >
              <option value="">+ 从期权链选合约</option>
              {chainContracts.map((c) => (
                <option key={c.occ_symbol} value={c.occ_symbol}>
                  {c.option_type === "call" ? "C" : "P"} {c.strike} · {fmtUsd(c.mid || c.last || 0)}
                </option>
              ))}
            </select>
          )}
          <button
            type="button"
            onClick={onAddLeg}
            className="inline-flex items-center gap-0.5 rounded border border-optic/50 bg-optic/10 px-2 py-0.5 text-[10.5px] font-semibold text-optic hover:bg-optic hover:text-slate-950"
          >
            <Plus className="h-3 w-3" />
            新增合约腿
          </button>
        </div>
      </div>

      <div className="min-h-0 flex-1 overflow-auto">
        <table className="w-full border-collapse text-[10.5px]">
          <thead className="sticky top-0 z-10 border-b border-hairline bg-rail text-ink2">
            <tr>
              <th className="px-1.5 py-1 text-left">方向</th>
              <th className="px-1.5 py-1 text-left">类型</th>
              <th className="px-1.5 py-1 text-right">行权价</th>
              <th className="px-1.5 py-1 text-left">到期日</th>
              <th className="px-1.5 py-1 text-right">张数</th>
              <th className="px-1.5 py-1 text-right">入场价($)</th>
              <th className="px-1.5 py-1 text-right">
                <OptionTermTooltip term="IV" />
                (%)
              </th>
              <th className="px-1.5 py-1 text-center">删</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-hairline/60">
            {legs.map((leg) => (
              <tr key={leg.id}>
                <td className="px-1 py-1">
                  <select
                    aria-label="买卖方向"
                    value={leg.side}
                    onChange={(e) =>
                      onUpdateLeg(leg.id, { side: e.target.value === "SELL" ? "SELL" : "BUY" })
                    }
                    className={`rounded border border-hairline bg-subtle px-1 py-0.5 font-bold outline-none ${
                      leg.side === "BUY" ? "text-up" : "text-down"
                    }`}
                  >
                    <option value="BUY">买入</option>
                    <option value="SELL">卖出</option>
                  </select>
                </td>
                <td className="px-1 py-1">
                  <select
                    aria-label="期权类型"
                    value={leg.option_type}
                    onChange={(e) =>
                      onUpdateLeg(leg.id, {
                        option_type: e.target.value === "put" ? "put" : "call",
                      })
                    }
                    className="font-mono-num rounded border border-hairline bg-subtle px-1 py-0.5 text-ink1 outline-none"
                  >
                    <option value="call">Call</option>
                    <option value="put">Put</option>
                  </select>
                </td>
                <td className="px-1 py-1 text-right">
                  <input
                    type="number"
                    step="0.5"
                    min="0.5"
                    value={leg.strike}
                    onChange={(e) =>
                      onUpdateLeg(leg.id, {
                        strike: Math.max(0.5, Number(e.target.value) || 0.5),
                      })
                    }
                    className="font-mono-num w-16 rounded border border-hairline bg-subtle px-1 py-0.5 text-right text-ink1 outline-none focus:border-optic"
                  />
                </td>
                <td className="px-1 py-1">
                  <input
                    type="date"
                    value={leg.expiration}
                    onChange={(e) =>
                      e.target.value && onUpdateLeg(leg.id, { expiration: e.target.value })
                    }
                    className="font-mono-num rounded border border-hairline bg-subtle px-1 py-0.5 text-ink1 outline-none focus:border-optic"
                  />
                </td>
                <td className="px-1 py-1 text-right">
                  <input
                    type="number"
                    min="1"
                    step="1"
                    value={leg.contracts}
                    onChange={(e) =>
                      onUpdateLeg(leg.id, {
                        contracts: Math.max(1, Math.round(Number(e.target.value) || 1)),
                      })
                    }
                    className="font-mono-num w-12 rounded border border-hairline bg-subtle px-1 py-0.5 text-right text-ink1 outline-none focus:border-optic"
                  />
                </td>
                <td className="px-1 py-1 text-right">
                  <input
                    type="number"
                    min="0"
                    step="0.05"
                    value={leg.entry_price}
                    onChange={(e) =>
                      onUpdateLeg(leg.id, {
                        entry_price: Math.max(0, Number(e.target.value) || 0),
                      })
                    }
                    className="font-mono-num w-16 rounded border border-hairline bg-subtle px-1 py-0.5 text-right text-gold outline-none focus:border-optic"
                  />
                </td>
                <td className="px-1 py-1 text-right">
                  <input
                    type="number"
                    min="1"
                    max="500"
                    step="1"
                    value={Math.round(leg.iv * 100)}
                    onChange={(e) =>
                      onUpdateLeg(leg.id, {
                        iv: Math.max(0.01, Math.min(5, (Number(e.target.value) || 35) / 100)),
                      })
                    }
                    className="font-mono-num w-12 rounded border border-hairline bg-subtle px-1 py-0.5 text-right text-optic outline-none focus:border-optic"
                  />
                </td>
                <td className="px-1 py-1 text-center">
                  <button
                    type="button"
                    disabled={legs.length <= 1}
                    onClick={() => onRemoveLeg(leg.id)}
                    className="rounded p-0.5 text-ink2 hover:text-up disabled:opacity-30"
                  >
                    <Trash2 className="h-3 w-3" />
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
