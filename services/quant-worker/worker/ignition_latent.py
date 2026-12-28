"""Confirm yesterday's selected stocks against a fresh, verified morning tape."""

import json
from datetime import date, datetime
from statistics import fmean

from worker.config import ensure_quant_api_importable

ensure_quant_api_importable()

from app.domains.cross_market.members import constituents  # noqa: E402
from app.domains.cross_market.store import rows  # noqa: E402
from app.domains.market import sessions  # noqa: E402
from app.domains.market.pulse_fields import observed  # noqa: E402
from app.domains.sector.membership import member_lists  # noqa: E402

from worker.latent_pool_store import archived  # noqa: E402


def previous_pool(db, rt, at):
    if not "09:30" <= at.strftime("%H:%M") <= "10:15":
        return []
    prev = sessions.prior_session(str(at.date()))
    if not prev:
        return []
    saved = archived(db, date.fromisoformat(prev))
    if saved is not None:
        return saved
    cached = rt.get_json("pgc:cross_market:latent_pool:" + prev)
    if isinstance(cached, list):
        pool = []
        for d in cached:
            if (not isinstance(d, dict) or not isinstance(d.get("code"), str) or not d["code"].strip()
                    or not isinstance(d.get("name"), str) or not d["name"].strip()
                    or not isinstance(d.get("picks"), list)):
                break
            members = d.get("members")
            if members is None:
                lookup = constituents if d["code"].startswith("SUB:") else member_lists
                members = lookup(db, prev).get(d["code"])
            if (not isinstance(members, list) or not members
                    or not all(isinstance(s, str) and s.strip() for s in members)
                    or any(not isinstance(p, dict) or p.get("symbol") not in members for p in d["picks"])):
                break
            if d["picks"]:
                pool.append(dict(d, members=members))
        else:
            return pool
    pool = []
    for r in rows(
        db,
        """SELECT subtheme_code,subtheme_name,top_members_json FROM subtheme_daily_pulse
                         WHERE trade_date=? ORDER BY rank_today,subtheme_code""",
        [prev],
    ):
        try:
            members = json.loads(r["top_members_json"] or "[]")
        except (TypeError, ValueError):
            continue
        if not isinstance(members, list):
            continue
        members = [m for m in members if isinstance(m, dict) and m.get("symbol")]
        if picks := [m for m in members if m.get("latent_selected")]:
            pool.append(
                dict(
                    code=r["subtheme_code"],
                    name=r["subtheme_name"],
                    members=[m["symbol"] for m in members],
                    picks=picks,
                )
            )
    return pool


def _confirmed(q, avg_vol, elapsed):
    prev = observed(q["prev_close"], positive=True)
    opening = observed(q["open"], positive=True)
    if not prev or not opening or not avg_vol:
        return False
    cap = 1.08 if q["symbol"].startswith(("300", "301", "688", "689")) else 1.05
    held = q["close"] >= opening or (q["vwap"] is not None and q["close"] >= q["vwap"])
    return opening <= prev * cap and held and q["vol"] * 240 / elapsed / avg_vol >= 1.15


def scan_latent_confirm(db, at, snapshot, directions, bars, old):
    """Return confirmed directions only. The common notifier owns the daily reservation."""
    day = str(at.date())
    ts = observed(snapshot.get("ts"))
    if (
        not ts
        or not 0 <= at.timestamp() - ts <= 300
        or not directions
        or not sessions.session_day(at.date())
        or snapshot.get("trade_date") != day
        or snapshot.get("is_closed_final") is not False
        or not "09:35" <= at.strftime("%H:%M") <= "10:15"
    ):
        return []
    quote_at = datetime.fromtimestamp(ts, sessions.CN)
    elapsed = (quote_at.hour * 60 + quote_at.minute - 570) + quote_at.second / 60
    if elapsed < 5:
        return []
    verified = set(snapshot.get("verified_symbols") or [])
    market = observed(
        db.fetch_scalar(
            """SELECT median(pct_chg) FROM screener_daily_snapshot WHERE trade_date=?
           AND symbol IN (SELECT unnest(?::VARCHAR[])) AND isfinite(pct_chg) AND close>0 AND isfinite(close)
           AND vol>0 AND isfinite(vol) AND amount_yi>0 AND isfinite(amount_yi)
           AND upper(name) NOT LIKE '%ST%' AND name NOT LIKE '%退%'""",
            [day, sorted(verified)],
        )
    )
    if market is None:
        return []
    picks = {p["symbol"] for d in directions for p in d["picks"]}
    if not (previous := sessions.prior_session(day)):
        return []
    dates = sessions.recent_sessions(previous, 5)
    volume = dict(
        db.fetchall_tuples(
            """SELECT symbol,avg(vol) FROM screener_daily_snapshot
           WHERE trade_date IN (SELECT unnest(?::DATE[])) AND symbol IN (SELECT unnest(?::VARCHAR[]))
           AND vol>0 AND isfinite(vol) GROUP BY symbol HAVING count(*)=5""",
            [dates, sorted(picks)],
        )
    )
    confirmed = []
    for d in directions:
        members = set(d["members"])
        group = members & bars.keys() & verified
        if not group or len(group) < 0.7 * len(members):
            continue
        changes = []
        for s in sorted(group):
            opening = bars[s]["open"] if elapsed < 6 else None
            before = observed(bars[s]["earlier"], old.get(s), opening, positive=True)
            if before:
                changes.append((bars[s]["close"] / before - 1) * 100)
        if len(changes) < 0.7 * len(members) or not 0.4 <= round(fmean(changes), 8) <= 3:
            continue
        gains = [bars[s]["pct_chg"] for s in sorted(group)]
        avg = fmean(gains)
        if avg < 1.2 or round(avg - market, 8) < 0.8 or sum(v > 0 for v in gains) < len(gains) * 0.65:
            continue
        for pick in d["picks"]:
            sym = pick["symbol"]
            if sym in group and _confirmed(bars[sym], volume.get(sym), elapsed):
                confirmed.append((d["code"], d["name"], avg))
                break
    return confirmed
