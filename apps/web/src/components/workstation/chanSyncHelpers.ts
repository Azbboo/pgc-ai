import { notifyManager, type QueryClient, type QueryKey } from "@tanstack/react-query";
import { matchesChanPrices } from "@/lib/chanAnchors";
import type { ChanOverlayResponse } from "@/lib/chanApi";
import { sanitizeAshareBars } from "@/lib/klineHelpers";
import type { UniversalKlineBar, UniversalKlineResponse } from "@/types/terminal";

type Chan = ChanOverlayResponse;
type Kline = UniversalKlineResponse;
type Basis = {
  symbol: string; period: string; range: string; adjust: string;
  count: number; latest?: string | null; adjusted?: boolean;
};
type Version = { query: object; count: number; observed: boolean };
export type Packet<T> = { data: T; published?: Version };

export function queryVersion(client: QueryClient, queryKey: QueryKey): Version | undefined {
  const query = client.getQueryCache().find({ queryKey, exact: true });
  return query && { query, count: query.state.dataUpdateCount, observed: query.getObserversCount() > 0 };
}

function sameVersion(a?: Version, b?: Version) {
  return !!a && a.query === b?.query && a.count === b.count;
}

const isPos = (n: unknown): n is number => typeof n === "number" && Number.isFinite(n) && n > 0;
const degraded = new Set(["upstream_timeout_or_empty", "no_data", "offline_empty"]);
export const tradeDay = (iso?: string | null) => typeof iso === "string" ? iso.slice(0, 10) : "";

function sameRequest(data: Chan | Kline, b: Basis) {
  return data.symbol === b.symbol && data.period === b.period && data.range === b.range && data.adjust_mode === b.adjust;
}

function sameSeries(c: Chan, k: Kline) {
  return c.adj_applied === k.adj_applied && c.bar_count === k.bars.length &&
    tradeDay(c.latest_trade_date) === tradeDay(k.latest_trade_date);
}

function validBasis(data: Chan | Kline, b: Basis, existing: Chan | Kline, count: number) {
  if (!sameRequest(data, b) || !Number.isInteger(count) || count <= 0 || typeof data.adj_applied !== "boolean") return false;
  const { data_origin: origin, stale_reason: reason } = data;
  if (reason && degraded.has(reason)) return false;
  if (origin !== "live" && !(origin === "cached" && reason === "previous_session") &&
      !(origin === undefined && existing.data_origin === undefined)) return false;
  const day = tradeDay(data.latest_trade_date);
  const floor = tradeDay(b.latest);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(day) || day < floor || day < tradeDay(existing.latest_trade_date)) return false;
  if (day === floor) {
    if (b.adjust === "qfq" && (b.adjusted || existing.adj_applied) && !data.adj_applied) return false;
    return count === b.count;
  }
  return b.count <= 1 || count >= Math.max(2, Math.floor(b.count * 0.8));
}

function validChan(data: Chan, b: Basis, existing: Chan) {
  return data && validBasis(data, b, existing, data.bar_count) &&
    isPos(data.latest_bar_high) && isPos(data.latest_bar_low) && isPos(data.latest_bar_close) &&
    data.latest_bar_high >= data.latest_bar_low && typeof data.visible_price_digest === "string" && !!data.visible_price_digest;
}

function validKline(data: Kline, b: Basis, existing: Kline) {
  if (!data || !Array.isArray(data.bars) || !validBasis(data, b, existing, data.bars.length)) return false;
  if (data.bar_count !== undefined && data.bar_count !== data.bars.length) return false;
  const clean = sanitizeAshareBars(data.bars);
  return clean.length === data.bars.length && clean.at(-1)?.iso === tradeDay(data.latest_trade_date);
}

function validDay(day: string) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(day)) return false;
  const date = new Date(day + "T00:00:00Z");
  return Number.isFinite(date.getTime()) && tradeDay(date.toISOString()) === day;
}

function usableOrigin(data: Chan | Kline) {
  return (data?.data_origin === "live" && !data.stale_reason) ||
    (data?.data_origin === "cached" && data.stale_reason === "previous_session");
}

/** Take a fresh snapshot on each retry. Either query may have advanced on reconnect. */
export function createChanRecovery(
  client: QueryClient, chanKey: QueryKey, klineKey: QueryKey, basis: Basis, active: () => boolean,
) {
  const cStart = queryVersion(client, chanKey), kStart = queryVersion(client, klineKey);
  const c = client.getQueryData<Chan>(chanKey), k = client.getQueryData<Kline>(klineKey);
  if (!cStart?.observed || !kStart?.observed || !c || !k || !sameRequest(c, basis) || !sameRequest(k, basis)) return;
  const bars = sanitizeAshareBars(k.bars);
  const cDay = tradeDay(c.latest_trade_date), kDay = bars.at(-1)?.iso ?? "";
  if (!validDay(cDay) || !validDay(kDay) || kDay !== tradeDay(k.latest_trade_date) || !(c.bar_count > 0)) return;

  // Date takes precedence over the size of a rolling window. At equal dates
  // repair missing bars first, then restore a missing adjustment.
  const order = cDay.localeCompare(kDay) || c.bar_count - bars.length ||
    Number(c.adj_applied === true) - Number(k.adj_applied === true);
  if (!order) return;
  const side = order < 0 ? "chan" : "kline";
  const target = side === "chan" ? chanKey : klineKey;
  const peer = side === "chan" ? klineKey : chanKey;
  const latest = cDay > kDay ? cDay : kDay;
  const validation = {
    ...basis, latest: cDay < kDay ? cDay : kDay, adjusted: side === "chan" ? c.adj_applied : k.adj_applied,
    count: Math.max(c.bar_count, bars.length),
  };
  let chan: Chan | undefined, kline: Kline | undefined;

  function usable(data: Chan | Kline) {
    return usableOrigin(data) && validDay(tradeDay(data.latest_trade_date)) &&
      !(basis.adjust === "none" && data.adj_applied);
  }
  function needsCompanion() {
    const first = side === "chan" ? chan : kline;
    return tradeDay(first?.latest_trade_date) > latest;
  }
  function ready() {
    const cNow = queryVersion(client, chanKey), kNow = queryVersion(client, klineKey);
    return active() && !!cNow?.observed && !!kNow?.observed && sameVersion(cStart, cNow) &&
      sameVersion(kStart, kNow) && client.getQueryState(target)?.fetchStatus === "idle" &&
      (!needsCompanion() || client.getQueryState(peer)?.fetchStatus === "idle");
  }
  const commit = () => {
    if (needsCompanion()) {
      // A new session must arrive as a pair. Never fall back to a single
      // write if the companion only matches the old window.
      if (!chan || !kline || !sameSeries(chan, kline) ||
          !matchesChanPrices(chan, sanitizeAshareBars(kline.bars)) || !ready()) return;
      notifyManager.batch(() => {
        client.setQueryData(chanKey, chan);
        client.setQueryData(klineKey, kline);
      });
    } else if (chan && sameSeries(chan, k) && bars.length === k.bars.length && ready()) {
      client.setQueryData(chanKey, chan);
    } else if (kline && sameSeries(c, kline) && ready()) {
      client.setQueryData(klineKey, kline);
    }
  };
  return {
    side, ready, needsCompanion, commit,
    receiveChan: ({ data }: Packet<Chan>) => {
      if (usable(data) && validChan(data, validation, c)) chan = data;
    },
    receiveKline: ({ data }: Packet<Kline>) => {
      if (usable(data) && validKline(data, validation, k)) kline = data;
    },
  };
}

/** A view owns its pair of versions even if another view shares one network response. */
export function createChanAttempt(
  client: QueryClient, chanKey: QueryKey, klineKey: QueryKey, basis: Basis,
  frame: () => { bars?: UniversalKlineBar[]; version?: Version }, active: () => boolean,
) {
  const cStart = queryVersion(client, chanKey), kStart = queryVersion(client, klineKey);
  let chan: Packet<Chan> | undefined;
  let kline: Packet<Kline> | undefined;

  function current() {
    if (!active() || !cStart || !kStart) return;
    const cNow = queryVersion(client, chanKey), kNow = queryVersion(client, klineKey);
    if ((cStart.observed && !cNow?.observed) || (kStart.observed && !kNow?.observed)) return;
    const c = client.getQueryData<Chan>(chanKey), k = client.getQueryData<Kline>(klineKey);
    if (!c || !k || !sameRequest(c, basis) || !sameRequest(k, basis)) return;
    if (!chan?.published && !kline?.published && !sameSeries(c, k)) return;
    const plotted = frame();
    const bars = plotted.bars?.length && sameVersion(kNow, plotted.version) ? plotted.bars : sanitizeAshareBars(k.bars);
    if (sameSeries(c, k) && c.bar_count === bars.length && tradeDay(c.latest_trade_date) === tradeDay(bars.at(-1)?.iso) &&
        matchesChanPrices(c, bars)) return;
    // Only an actual publication of this exact coalesced response may advance a stamp.
    if (!sameVersion(cNow, chan?.published ?? cStart) || !sameVersion(kNow, kline?.published ?? kStart)) return;
    const onBasis = (data: Chan | Kline, count: number) => tradeDay(data.latest_trade_date) === tradeDay(basis.latest) &&
      count === basis.count && (basis.adjusted == null || data.adj_applied === basis.adjusted);
    if (!chan?.published && !onBasis(c, c.bar_count)) return;
    if (!kline?.published && !onBasis(k, k.bars.length)) return;
    return { c, k };
  }

  function plan() {
    const live = current();
    if (!live) return;
    const c = chan && validChan(chan.data, basis, live.c) ? chan : undefined;
    const k = kline && validKline(kline.data, basis, live.k) ? kline : undefined;
    if (c && k && sameSeries(c.data, k.data)) {
      return { c: c.published ? undefined : c, k: k.published ? undefined : k };
    }
    // A single response can update prices, but never change either side's window or adjustment.
    if (c && !c.published && sameSeries(c.data, live.k)) return { c, k: undefined };
    if (k && !k.published && sameSeries(live.c, k.data)) return { c: undefined, k };
  }

  function cancel(key: QueryKey) {
    if (client.getQueryState(key)?.fetchStatus !== "idle") void client.cancelQueries({ queryKey: key, exact: true });
  }

  function commit() {
    const proposed = plan();
    if (!proposed) return;
    // TanStack cancellation reverts state synchronously. Re-check both sides after
    // cancellation, before the first write, without yielding to ordinary reads.
    if (proposed.c) cancel(chanKey);
    if (proposed.k) cancel(klineKey);
    const checked = plan();
    if (!checked || checked.c !== proposed.c || checked.k !== proposed.k) return;
    notifyManager.batch(() => {
      if (checked.c) {
        client.setQueryData(chanKey, checked.c.data);
        checked.c.published = queryVersion(client, chanKey);
      }
      if (checked.k) {
        client.setQueryData(klineKey, checked.k.data);
        checked.k.published = queryVersion(client, klineKey);
      }
    });
  }

  return {
    ready: () => !!current(),
    receiveChan: (packet: Packet<Chan>) => { chan = packet; commit(); },
    receiveKline: (packet: Packet<Kline>) => { kline = packet; commit(); },
  };
}
