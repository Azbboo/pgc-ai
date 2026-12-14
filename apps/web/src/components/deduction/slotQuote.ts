import { domesticQuote } from "@/lib/domesticQuote";
import type { LiveTick, PositionSlot } from "@/types/core";

export const validPrice = (v: number | null) => v != null && Number.isFinite(v) && v > 0;
export function difference(price: number | null, reference: number) {
  if (price == null || !validPrice(price) || !validPrice(reference)) return null;
  const diff = ((price - reference) / reference) * 100;
  return Number.isFinite(diff) ? diff : null;
}

export function slotQuote(slot: PositionSlot, tick: LiveTick | undefined, now: Date) {
  const quote = domesticQuote(
    slot.symbol,
    {
      day: slot.quote_day,
      price: slot.live_price,
      change: slot.live_chg_pct,
    },
    tick,
    now
  );
  const { stop, trig, target } = slot;
  const price = quote.price;
  const valid = validPrice(stop) && stop < trig && trig < target && validPrice(target);
  const diff = difference(price, trig);
  const status =
    price === null
      ? "missing"
      : !valid
        ? "incomplete"
        : price <= stop
          ? "stop"
          : price >= target
            ? "target"
            : diff !== null && Math.abs(diff) <= 2.5
              ? "near"
              : "waiting";
  const min = Math.min(stop, price ?? stop);
  const max = Math.max(target, price ?? target);
  const position = (value: number) => (valid ? 100 * ((value - min) / (max - min)) : null);
  return { quote, status, valid, position } as const;
}
