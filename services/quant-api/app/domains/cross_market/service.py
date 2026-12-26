"""Snapshot readers. They never hydrate an analytical file or fetch external data."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, time

from .clocks import cn_time, observation_time
from .store import rows
from .strategy_clusters import strategy_clusters
from .subtheme_pulse import (
    STAGES,
    active_subtheme,
    compute_pulses,
    latent_directions,
    recheck_pulse_hits,
    reconcile_flows,
)
from .us_trends import HISTORY_START, us_trends


def pulse_rows(db, day, cutoff_cn=None, *, live_only=False):
    at = observation_time(cutoff_cn)
    if not day or str(day) > str(at.date()) or (str(day) == str(at.date()) and at.time() < time(9, 30)):
        return []
    # Persisted timestamps are UTC. A later wall clock cannot widen a dated observation.
    at = min(at, datetime.combine(date.fromisoformat(str(day)), time.max, at.tzinfo))
    data = rows(
        db,
        """SELECT * FROM subtheme_daily_pulse WHERE trade_date=?
        AND (us_trade_date IS NULL OR us_trade_date<trade_date)
        AND updated_at<=? ORDER BY rank_today NULLS LAST,subtheme_code""",
        [day, at.astimezone(UTC).replace(tzinfo=None)],
    )
    if not data:
        return []
    if live_only or str(day) == cn_time().date().isoformat():
        recheck_pulse_hits(db, day, data, minute=_minute(day, at))
    reconcile_flows(db, day, data, closed=at.time() >= time(15))
    return data


def resolve_pulses(db, day, cutoff_cn=None, *, live_only=False, published=None):
    """Share a dated fallback for latent selection. A recomputation is not a published strategy vote."""
    if not day:
        return [], []
    at = observation_time(cutoff_cn)
    if published is None:
        published = pulse_rows(db, day, at, live_only=live_only)
    data = published or compute_pulses(db, day, cutoff_cn=at, live_only=live_only)
    return data, latent_directions(db, day, data, at)


def _minute(day, at):
    if str(day) == str(at.date()) and at.time() < time(15):
        return at.strftime("%H:%M")
    return None


def arena_clusters(db, day, *, cutoff_cn=None, pulses=None, live_only=False):
    at = observation_time(cutoff_cn)
    if not day or str(day) > str(at.date()) or (str(day) == str(at.date()) and at.time() < time(9, 30)):
        return []
    if pulses is None:
        pulses = pulse_rows(db, day, at, live_only=live_only)
    return strategy_clusters(db, day, minute=_minute(day, at), pulses=pulses, live_only=live_only, cutoff_cn=at)


def cross_market(db, trade_date: date | None = None, as_of: date | None = None, include_members=False):
    now = cn_time()
    end = min(as_of or now.date(), now.date())
    day = trade_date
    if not day:
        latest = rows(
            db, "SELECT max(trade_date) AS day FROM screener_daily_snapshot WHERE trade_date<=?", [end]
        )
        day = latest[0]["day"] if latest else None
    if not day or day < HISTORY_START or day > end:
        return dict(trade_date=None, us_trends=[], subthemes=[], strategy_clusters=[], latent_directions=[])
    live_only = not trade_date and not as_of
    data, selected = resolve_pulses(db, day, now, live_only=live_only)
    pulses = []
    for p in data:
        item = {k: v for k, v in p.items() if not k.endswith("_json") and k != "updated_at"}
        for field in ("strategy_cluster_symbols", "top_members", "signal_reasons"):
            item[field] = json.loads(p[field + "_json"] or "[]")
        if not include_members:
            item["top_members"] = []
        item["stage_label"] = STAGES[p["stage"]]
        pulses.append(item)
    return dict(
        trade_date=day,
        us_trends=us_trends(db, day, now),
        subthemes=pulses,
        latent_directions=[{k: v for k, v in d.items() if k != "members"} for d in selected],
        strategy_clusters=arena_clusters(db, day, cutoff_cn=now, pulses=data, live_only=live_only),
    )


def brief_context(db, day, observation, cutoff_cn, *, live_only=False):
    live_only = live_only or str(day) == cn_time().date().isoformat()
    us = sorted(
        (t for t in us_trends(db, day, cutoff_cn) if t["ret_1d"] is not None), key=lambda t: -t["ret_1d"]
    )
    pulses = pulse_rows(db, observation, cutoff_cn, live_only=live_only)
    _, selected = resolve_pulses(db, observation, cutoff_cn, live_only=live_only, published=pulses)
    clusters = arena_clusters(db, observation, cutoff_cn=cutoff_cn, pulses=pulses, live_only=live_only)
    active = sorted((p for p in pulses if active_subtheme(p)), key=lambda p: p["stage"] != "EARLY_IGNITION")

    def summary(t):
        return {k: t[k] for k in ("symbol", "subtheme_name", "us_trade_date", "ret_1d", "ret_5d")}

    return dict(
        cross_market_us=dict(
            strong=[summary(t) for t in us if t["ret_1d"] > 0][:3],
            weak=[summary(t) for t in reversed(us) if t["ret_1d"] < 0][:3],
        ),
        early_ignition=dict(
            trade_date=observation,
            latent_directions=[
                {k: d[k] for k in ("code", "name", "wave_label", "picks")}
                for d in selected
            ],
            subthemes=[
                dict(
                    subtheme_name=p["subtheme_name"],
                    early_ignition_score=p["early_ignition_score"],
                    avg_pct=p["avg_pct"],
                    strategy_cluster_cnt=p["strategy_cluster_cnt"],
                    stage=p["stage"],
                    stage_label=STAGES[p["stage"]],
                )
                for p in active[:6]
            ],
            strategy_clusters=[
                {k: c[k] for k in ("cluster_name", "stock_count", "strategy_count")} for c in clusters[:6]
            ],
        ),
    )


def search_terms(db, day, observation, cutoff_cn, *, live_only=False):
    facts = brief_context(db, day, observation, cutoff_cn, live_only=live_only)
    names = [t["subtheme_name"] for t in facts["cross_market_us"]["strong"][:1]]
    names.extend(t["subtheme_name"] for t in facts["early_ignition"]["subthemes"][:1])
    return f"{day} " + " ".join(dict.fromkeys(names or ["美股行业", "A股板块异动"])) + " 最新催化"
