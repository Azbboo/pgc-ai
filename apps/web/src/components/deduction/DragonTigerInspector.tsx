import { AlertTriangle } from "lucide-react";
import { isReadOnlySession } from "@/lib/authSession";
import { fmtPct } from "@/lib/formatters";
import { useAuthStore } from "@/stores/useTerminalStore";
import type { DragonTigerSeatRow, DragonTigerStockItem } from "@/types/terminal";
import {
  direction,
  fmtWan,
  formatSeatAuthReason,
  gradeTone,
  isSameSeatLabel,
  netYi,
  seatBalance,
  structureEdge,
  turnover,
} from "./lhbHelpers";

const roles = { HOT: "游资", INST: "机构", QUANT: "量化", LASA: "拉萨天团", NORTH: "北向", NORMAL: "席位" };

interface InspectorProps {
  stock: DragonTigerStockItem;
  inPlan: boolean;
  canWrite?: boolean;
  blockReason?: string;
  onSelectStock: (symbol: string) => void;
  onAddToPlan: (symbol: string, name: string) => void;
  openSeatDossier: (name: string) => void;
}

function SeatAudit({ seats, buy, openSeatDossier }: Pick<InspectorProps, "openSeatDossier"> & {
  seats: DragonTigerSeatRow[];
  buy: boolean;
}) {
  const tone = buy ? "text-up" : "text-down";
  return (
    <section className="min-w-0">
      <h4 className={`border-y border-hairline bg-rail px-3 py-1.5 font-semibold ${tone}`}>
        {buy ? "买入前五" : "卖出前五"}
      </h4>
      <ol className="divide-y divide-hairline">
        {seats.slice(0, 5).map((seat, index) => {
          const duplicateLabel = isSameSeatLabel(seat.trader_name, seat.seat_name);
          const displayReason = formatSeatAuthReason(seat, buy);
          return (
            <li key={index} className="px-3 py-2 text-[11px]">
              <div className="flex items-center gap-1.5">
                <span className="rounded-subtle bg-subtle px-1 text-ink2">{roles[seat.role_type]}</span>
                <span className={`truncate font-medium ${gradeTone[seat.auth_grade]}`}>{seat.auth_label}</span>
                <b className={`font-mono-num ml-auto shrink-0 text-xs ${tone}`}>
                  {fmtWan(buy ? seat.buy_wan : -seat.sell_wan)}
                </b>
              </div>
              <button
                type="button"
                title={seat.seat_name}
                onClick={() => openSeatDossier(seat.trader_name || seat.seat_name)}
                className="mt-1 block w-full truncate text-left text-ink1 hover:text-optic hover:underline"
              >
                {seat.trader_name && !duplicateLabel ? (
                  <>
                    <strong>{seat.trader_name} · </strong>
                    {seat.seat_name}
                  </>
                ) : (
                  <strong>{seat.seat_name || seat.trader_name}</strong>
                )}
              </button>
              {seat.auth_grade !== "NORMAL" && displayReason && (
                <p className="mt-0.5 line-clamp-2 leading-relaxed text-ink2" title={displayReason}>
                  {displayReason}
                </p>
              )}
            </li>
          );
        })}
      </ol>
      {!seats.length && <p className="p-3 text-ink2">暂无席位明细</p>}
    </section>
  );
}

export function DragonTigerInspector({
  stock,
  inPlan,
  canWrite = true,
  blockReason,
  onSelectStock,
  onAddToPlan,
  openSeatDossier,
}: InspectorProps) {
  const authUser = useAuthStore((s) => s.authUser);
  const accessToken = useAuthStore((s) => s.accessToken);
  const readOnly = isReadOnlySession(authUser, accessToken);
  const { buy, sell, net, buyPct } = seatBalance(stock);
  const hasAmounts = buy > 0 || sell > 0;
  const disclosed = (stock.buy_seats?.length ?? 0) + (stock.sell_seats?.length ?? 0) > 0;
  return (
    <aside aria-label="席位验真与买五卖五资金天平"
      className="min-h-0 min-w-0 bg-panel text-ink1 lg:overflow-y-auto">
      <header className="flex flex-wrap items-center gap-x-2 gap-y-1 border-b border-hairline px-3 py-2">
        <h3 className="text-sm font-bold">{stock.name}</h3>
        <span className="font-mono-num text-ink2">{stock.code}</span>
        <b className={`font-mono-num ${direction(stock.pct_chg)}`}>{fmtPct(stock.pct_chg)}</b>
        <span>榜净 <b className={`font-mono-num ${direction(stock.lhb_net_yi)}`}>{netYi(stock.lhb_net_yi)}</b></span>
        <span className="font-mono-num text-ink2">换手 {turnover(stock.turnover_rate)}</span>
        <button className="desk-button ml-auto" data-preview-symbol={stock.symbol} data-stock-name={stock.name}
          onClick={() => onSelectStock(stock.symbol)}>看走势</button>
        <button
          className="desk-button !text-optic disabled:cursor-not-allowed disabled:!text-ink2"
          disabled={!canWrite}
          title={!canWrite ? blockReason || "风险清单暂不可用" : undefined}
          onClick={() => (canWrite || readOnly) && onAddToPlan(stock.symbol, stock.name)}
        >
          {inPlan ? "已加计划" : "+计划"}
        </button>
      </header>
      <section className="px-3 py-3" aria-label="前五席位资金对比">
        <div className="flex justify-between gap-1 text-[11px] text-ink2">
          <span>买五总额 <b className="font-mono-num text-up">{disclosed ? fmtWan(buy) : "—"}</b></span>
          <span>净差 <b className={`font-mono-num ${direction(net)}`}>{disclosed ? fmtWan(net) : "—"}</b></span>
          <span>卖五总额 <b className="font-mono-num text-down">{disclosed ? fmtWan(-sell) : "—"}</b></span>
        </div>
        <div aria-hidden className="mt-2 flex h-1.5 overflow-hidden rounded-sm bg-subtle">
          {hasAmounts && <>
            <span className="bg-up" style={{ width: buyPct + "%" }} />
            <span className="bg-down" style={{ width: (100 - buyPct) + "%" }} />
          </>}
        </div>
      </section>
      <div className="space-y-2 px-3 pb-3">
        <p className={`border-l-2 pl-2 leading-5 ${structureEdge[stock.structure_tone]}`}>
          <b className="mr-2">{stock.structure_tag}</b>{stock.verdict}
        </p>
        {stock.spoof_warning && (
          <p className="flex gap-2 border-l-2 border-gold bg-gold/5 px-2 py-1.5 leading-5 text-gold">
            <AlertTriangle className="mt-0.5 shrink-0" size={14} />{stock.spoof_warning}
          </p>
        )}
      </div>
      <div className="grid grid-cols-1 divide-hairline sm:grid-cols-2 sm:divide-x lg:grid-cols-1 lg:divide-x-0 xl:grid-cols-2 xl:divide-x">
        <SeatAudit seats={stock.buy_seats} buy openSeatDossier={openSeatDossier} />
        <SeatAudit seats={stock.sell_seats} buy={false} openSeatDossier={openSeatDossier} />
      </div>
    </aside>
  );
}
