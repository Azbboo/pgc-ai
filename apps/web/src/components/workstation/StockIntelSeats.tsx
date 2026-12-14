"use client";

import { Users } from "lucide-react";
import { fmtPrice } from "@/lib/formatters";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { IntelStockDossier, IntelLhbSeat } from "@/types/terminal";

function seatTagCls(cat: IntelLhbSeat["seat_category"]) {
  if (cat === "HOT_MONEY") return "bg-up/15 text-up border-up/40";
  if (cat === "INSTITUTION") return "bg-gold/15 text-gold border-gold/40";
  if (cat === "NORTHBOUND") return "bg-optic/15 text-optic border-optic/40";
  if (cat === "RETAIL_QUANT") return "bg-purpleWarn/15 text-purpleWarn border-purpleWarn/40";
  return "bg-subtle text-ink2 border-hairline";
}

export function StockIntelSeats({ lhb }: { lhb: IntelStockDossier["lhb"] }) {
  const openSeatDossier = useTerminalStore((s) => s.openSeatDossier);
  const lhbLatest = lhb.latest;

  return (
    <div className="px-4 py-3">
      <div className="flex items-center justify-between gap-2">
        <span className="flex items-center gap-1 font-semibold text-ink1">
          <Users className="h-3.5 w-3.5 text-gold" />
          游资龙虎榜透视
        </span>
        {lhbLatest && (
          <span
            className={`rounded border px-1.5 py-0.5 text-[11px] font-bold ${
              lhbLatest.seat_profile.includes("拉萨") || lhbLatest.seat_profile.includes("兑现")
                ? "border-purpleWarn/50 bg-purpleWarn/15 text-purpleWarn"
                : lhbLatest.net_yi >= 0
                ? "border-up/40 bg-up/15 text-up"
                : "border-down/40 bg-down/15 text-down"
            }`}
          >
            {lhbLatest.seat_profile}
          </span>
        )}
      </div>

      {!lhbLatest ? (
        <div className="py-3 text-center text-xs text-ink2">近 5 个交易日暂无龙虎榜上榜记录</div>
      ) : (
        <div className="mt-1.5 space-y-2">
          <div className="font-mono-num flex flex-wrap items-center justify-between gap-1 rounded bg-subtle px-2 py-1 text-xs">
            <span className="text-ink2">{lhbLatest.trade_date}</span>
            <span>
              买 <b className="text-up">{lhbLatest.buy_yi.toFixed(2)}亿</b> / 卖{" "}
              <b className="text-down">{lhbLatest.sell_yi.toFixed(2)}亿</b>
            </span>
            <span className={`font-bold ${lhbLatest.net_yi >= 0 ? "text-up" : "text-down"}`}>
              净 {lhbLatest.net_yi >= 0 ? "+" : ""}
              {lhbLatest.net_yi.toFixed(2)}亿
            </span>
          </div>
          <p className="text-xs leading-relaxed text-ink2">{lhbLatest.profile_note}</p>

          {[lhb.buy_seats, lhb.sell_seats].map((items, index) => {
            if (!items.length) return null;
            const buying = index === 0;
            const tone = buying ? "text-up" : "text-down";
            return (
              <div key={index} className="space-y-1">
                <div className={`font-semibold ${tone}`}>{buying ? "买入" : "卖出"}前五席位</div>
                {items.map((seat) => {
                  const trader = seat.hot_money_tag || seat.seat_name;
                  const shortName = seat.seat_name.replace("证券股份有限公司", "").replace("有限责任公司", "");
                  return (
                    <button
                      key={seat.seat_idx}
                      type="button"
                      onClick={() => openSeatDossier(trader)}
                      title={`查看「${trader}」近60日胜率与历史交易`}
                      className="flex w-full items-center justify-between gap-1.5 rounded bg-subtle/60 px-2 py-2 text-left transition-colors hover:bg-subtle hover:ring-1 hover:ring-optic/40"
                    >
                      <span className="flex min-w-0 items-center gap-1">
                        {seat.hot_money_tag && (
                          <span className={`shrink-0 rounded border px-1 text-[11px] font-semibold ${seatTagCls(seat.seat_category)}`}>
                            {seat.hot_money_tag}
                          </span>
                        )}
                        <span className="truncate text-ink1 hover:text-optic" title={seat.seat_name}>
                          {shortName}
                        </span>
                      </span>
                      <span className={`font-mono-num shrink-0 font-semibold ${tone}`}>
                        {buying ? "+" : "-"}{fmtPrice(buying ? seat.buy_yi : seat.sell_yi)}亿
                      </span>
                    </button>
                  );
                })}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
