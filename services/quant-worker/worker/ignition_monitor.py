"""At most one first move and one stronger confirmation per session, across workers."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from statistics import fmean

from worker.config import ensure_quant_api_importable
from worker.ignition_delivery import deliver_once
from worker.ignition_latent import previous_pool, scan_latent_confirm

ensure_quant_api_importable()

from app.domains.barrage.strategy_signals import publish_ignition_signal  # noqa: E402
from app.domains.cross_market.members import constituents  # noqa: E402
from app.domains.cross_market.strategy_clusters import strategy_hits  # noqa: E402
from app.domains.cross_market.subtheme_catalog import BY_CODE  # noqa: E402
from app.domains.market import sessions  # noqa: E402
from app.domains.market.pulse_fields import observed  # noqa: E402
from app.domains.monitor.history import record_alert  # noqa: E402
from app.domains.monitor.preferences import preferences  # noqa: E402
from app.engines.sector_anomaly_engine import classify_sector_anomaly  # noqa: E402

logger = logging.getLogger(__name__)


def _notify(db, rt, at, code, rapid, hits, gain, *, latent_name=None):
    day = str(at.date())
    prefix = f"pgc:ignition:{day}:{code}"
    if not rt.is_redis_enabled:
        return 0
    try:
        prior = rt.get_json(prefix + ":evidence")
    except Exception:
        return 0
    if latent_name:
        phase, label = "latent_confirm", "潜伏早盘确认"
    elif prior is None:
        phase, label = "first", "初动异动"
    elif (
        rapid
        and hits >= 2
        and isinstance(prior, dict)
        and (not prior.get("rapid") or hits > prior.get("hits", 0) or gain >= prior.get("gain", gain) + 1)
    ):
        phase, label = "upgrade", "共振升级"
    else:
        return 0
    name = latent_name or BY_CODE[code].name
    text = f"{name} · {label}，板块均涨{gain:+.2f}%"
    if rapid:
        text += "，五分钟加速"
    if hits >= 2:
        text += f"，策略集中选出{hits}只"
    payload = dict(
        source="ignition",
        phase=phase,
        priority=3,
        subject=code + (":upgrade" if phase == "upgrade" else ":first"),
        rule_type="breadth",
        sector=code,
        day=day,
        symbol="",
        name=name,
        message=text,
    )
    events = []

    def deliver(tx):
        delivered = 0
        owners = tx.fetchall_dicts(
            """SELECT user_id FROM users WHERE status='active' AND user_id<>'user-demo-trader'
                AND last_active_at>=? AND last_active_at<=? AND role IN ('admin','trader','member')""",
            [
                at.astimezone(UTC).replace(tzinfo=None) - timedelta(days=14),
                at.astimezone(UTC).replace(tzinfo=None),
            ],
        )
        for owner in owners:
            uid = owner["user_id"]
            try:
                policy = preferences(tx, uid)
                if policy["settings"]["discoveries"]:
                    delivered += int(record_alert(tx, uid, "CN_A", payload, at=at, policy=policy) is not None)
            except Exception:
                logger.warning("Member alert unavailable")
        try:
            delivered += int(bool(publish_ignition_signal(tx, rt, day, code, phase, text, at=at, after_commit=events)))
        except Exception:
            # The inbox and its daily reservation are independent of the optional public announcement.
            logger.warning("Ignition barrage failed day=%s sector=%s phase=%s", day, code, phase)
        return delivered > 0

    if not deliver_once(db, rt, day, code, phase, deliver):
        return 0
    try:
        if phase != "upgrade":
            rt.set_json(prefix + ":evidence", dict(rapid=rapid, hits=hits, gain=gain), ttl_seconds=100800, shared=True)
    except Exception:
        logger.warning("Ignition evidence cache unavailable for %s", day)
    try:
        for publish in events:
            publish()
    except Exception:
        logger.warning("Ignition persisted, broadcast unavailable for %s", day)
    return 1


def scan_slot(at):
    return at.replace(minute=at.minute // 5 * 5, second=0, microsecond=0)


def _reference_quotes(snapshot, quote_ts):
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("quotes"), dict):
        return {}
    before = observed(snapshot.get("ts"))
    if not before or not 240 <= quote_ts - before <= 420:
        return {}
    start = datetime.fromtimestamp(before, sessions.CN).strftime("%H:%M")
    end = datetime.fromtimestamp(quote_ts, sessions.CN).strftime("%H:%M")
    if "09:30" <= start <= end <= "11:30" or "13:00" <= start <= end <= "14:55":
        return snapshot["quotes"]
    return {}


def scan_ignition(db, rt, at):
    at = at.astimezone(sessions.CN)
    day, minute = str(at.date()), at.strftime("%H:%M")
    if not sessions.session_day(at.date()) or not (
        "09:30" <= minute <= "11:30" or "13:00" <= minute <= "14:55"
    ):
        return 0
    if not rt.is_redis_enabled:
        return 0
    meta = rt.get_json("pgc:screener:last_sync:" + day)
    if not isinstance(meta, dict) or meta.get("trade_date") != day or meta.get("is_closed_final") is not False:
        return 0
    ts = observed(meta.get("ts"))
    if not ts or not 0 <= at.timestamp() - ts <= 300:
        return 0
    verified = set(meta.get("verified_symbols") or [])
    pools = constituents(db, day)
    latent = previous_pool(db, rt, at)
    watching = {d["code"] for d in latent}
    slot = scan_slot(at)
    slot_key = slot.strftime("%H:%M")
    quote_time = datetime.fromtimestamp(ts, sessions.CN)
    session_start = "09:30" if minute <= "11:30" else "13:00"
    lower = max(session_start, (quote_time - timedelta(minutes=7)).strftime("%H:%M"))
    upper = (quote_time - timedelta(minutes=4)).strftime("%H:%M")
    target = quote_time - timedelta(minutes=5)
    target_seconds = (target - target.replace(hour=0, minute=0, second=0, microsecond=0)).total_seconds()
    eligible = verified & set().union(*pools.values(), *(d["members"] for d in latent))
    if not eligible:
        return 0
    quotes = db.fetchall_dicts(
        """WITH earlier AS (
            SELECT symbol,price,epoch(try_cast(minute_label AS TIME))-? AS delta
            FROM intraday_vwap_bars
            WHERE trade_date=? AND minute_label BETWEEN ? AND ?
              AND import_batch<>'' AND isfinite(price) AND price>0 AND delta BETWEEN -120 AND 60
            QUALIFY row_number() OVER (PARTITION BY symbol ORDER BY abs(delta),minute_label)=1
        )
        , current_vwap AS (
            SELECT symbol,arg_max(vwap_price,minute_label) AS vwap FROM intraday_vwap_bars
            WHERE trade_date=? AND minute_label BETWEEN ? AND ? AND import_batch<>''
            AND isfinite(vwap_price) AND vwap_price>0 GROUP BY symbol
        )
        SELECT s.symbol,s.pct_chg,s.close,s.open,s.prev_close,s.vol,v.vwap,b.price AS earlier,b.delta,
               l.symbol IS NOT NULL AS sealed
        FROM screener_daily_snapshot s LEFT JOIN earlier b ON s.symbol=b.symbol
        LEFT JOIN current_vwap v ON s.symbol=v.symbol
        LEFT JOIN limit_pool_history l ON l.trade_date=s.trade_date AND l.symbol=s.symbol
          AND l.limit_type='u' AND NOT l.is_break AND l.first_time<=?
        WHERE s.trade_date=? AND s.symbol IN (SELECT unnest(?::VARCHAR[]))
          AND s.close>0 AND isfinite(s.close) AND isfinite(s.pct_chg) AND s.vol>0 AND isfinite(s.vol)
          AND s.amount_yi>0 AND isfinite(s.amount_yi) AND upper(s.name) NOT LIKE '%ST%' AND s.name NOT LIKE '%退%'
          AND NOT EXISTS (SELECT 1 FROM stock_fundamental_risk f WHERE f.symbol=s.symbol
                          AND f.as_of_date=s.trade_date AND (f.is_st_official OR f.is_suspended))""",
        [target_seconds, day, lower, upper,
         day, max(session_start, (quote_time-timedelta(minutes=2)).strftime("%H:%M")),
         quote_time.strftime("%H:%M"), minute, day, sorted(eligible)],
    )
    bars = {q["symbol"]: q for q in quotes}
    # Resolve a single baseline for both scans. Compare actual timestamps, not cache slot names.
    slots = {scan_slot(quote_time - timedelta(minutes=m)) for m in (7, 4)}
    slots.update((slot - timedelta(minutes=5), scan_slot(quote_time), slot))
    for prior in sorted(slots):
        snapshot = rt.get_json(f"pgc:ignition:quotes:{day}:" + prior.strftime("%H:%M"))
        for sym, price in _reference_quotes(snapshot, ts).items():
            if sym not in bars or not (price := observed(price, positive=True)):
                continue
            bar = bars[sym]
            delta = float(snapshot["ts"]) - target.timestamp()
            if bar["delta"] is None or abs(delta) < abs(bar["delta"]):
                bar.update(earlier=price, delta=delta)
    if quote_time.strftime("%H:%M") == "09:35":
        for bar in bars.values():
            opening = observed(bar["open"], positive=True)
            if opening and bar["delta"] is not None and quote_time.second + quote_time.microsecond / 1e6 < abs(bar["delta"]):
                bar["earlier"] = opening
    rt.set_json(
        f"pgc:ignition:quotes:{day}:{slot_key}",
        {"ts": ts, "quotes": {s: q["close"] for s, q in bars.items()}},
        ttl_seconds=660,
        shared=True,
    )
    fresh_since = max("09:25", (at - timedelta(minutes=10)).strftime("%H:%M"))
    hits = strategy_hits(db, day, minute, fresh_since=fresh_since, live_only=True)
    adv = db.fetch_scalar(
        "SELECT count(*) FROM screener_daily_snapshot WHERE trade_date=? AND pct_chg>0", [day]
    )
    sent = 0
    for code, name, avg in scan_latent_confirm(db, at, meta, latent, bars, {}):
        sent += _notify(db, rt, at, code, False, 0, avg, latent_name=name)
    for code, members in pools.items():
        if code in watching:
            continue
        group = bars.keys() & set(members)
        if len(group) < 3 or len(group) < len(members) * 0.7:
            continue
        changes = []
        for sym in group:
            before = observed(bars[sym]["earlier"], positive=True)
            if before:
                changes.append((bars[sym]["close"] / before - 1) * 100)
        speed = fmean(changes) if len(changes) >= max(3, len(group) * 0.6) else None
        gain = fmean(bars[s]["pct_chg"] for s in group)
        classification = classify_sector_anomaly(
            event_time=minute,
            speed_5m_pct=speed or 0,
            sector_gain_pct=gain,
            has_early_leader_seal=any(bars[s]["sealed"] for s in group),
            market_advancers=adv,
        )
        if classification.kind in ("LAGGARD", "BLEED") or gain <= 0:
            continue
        rapid = classification.kind == "IGNITE" or (speed is not None and speed >= 1.8 and gain >= 1.5)
        linked = [hits[s] for s in group & hits.keys() if (hits[s]["pct_chg"] or 0) > 0 and bars[s]["pct_chg"] > 0]
        count = len(linked) if any(set(r["strategies"]) - {"consumer_dividend_rotation"} for r in linked) else 0
        if rapid or count >= 2:
            sent += _notify(db, rt, at, code, rapid, count, gain)
    return sent
