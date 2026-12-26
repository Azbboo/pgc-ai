"""One vote per stock. Daily decisions never read subsequent outcomes."""

import json
from collections import defaultdict
from datetime import UTC
from statistics import fmean

from app.domains.market.pulse_fields import observed
from app.domains.strategy.tracking import RULESET, eligible_release, published_spec
from app.engines.strategy_arena import STRATEGY_BY_ID, is_retired_strategy

from .clocks import cn_time, observation_time
from .members import constituents
from .store import rows
from .subtheme_catalog import BY_CODE


def strategy_hits(db, day, minute=None, *, fresh_since="00:00", live_only=False):
    current = live_only or str(day) == cn_time().date().isoformat()
    if minute:
        result = rows(
            db,
            """SELECT symbol,name,industry,strategy_id,max_score AS score,latest_pct_chg AS pct_chg
            FROM strategy_intraday_signals WHERE trade_date=? AND first_grade<>'AVOID'
              AND first_seen_at<=? AND last_seen_at BETWEEN ? AND ? AND status IN ('ACTIVE','LIMIT_UP')
              AND upper(name) NOT LIKE '%ST%' AND name NOT LIKE '%退%'
              AND coalesce(first_signal_tag,'') NOT LIKE '%尾段砸盘%'""",
            [day, minute, fresh_since, minute],
        )
    else:
        result = rows(
            db,
            """SELECT symbol,name,industry,strategy_id,score,pct_chg FROM strategy_daily_picks
            WHERE trade_date=? AND grade<>'AVOID' AND upper(name) NOT LIKE '%ST%' AND name NOT LIKE '%退%'""",
            [day],
        )
    hits = {}
    for r in result:
        if current and is_retired_strategy(r["strategy_id"]):
            continue
        score = observed(r["score"])
        if score is None or not r["symbol"] or not r["strategy_id"]:
            continue
        sym = r["symbol"].upper()
        stock = hits.setdefault(
            sym,
            dict(
                symbol=sym,
                name=r["name"],
                industry=r["industry"],
                score=score,
                pct_chg=observed(r["pct_chg"]),
                strategies=[],
            ),
        )
        if score > stock["score"]:
            stock.update(score=score, pct_chg=observed(r["pct_chg"]))
        stock["strategies"] = sorted(set(stock["strategies"]) | {r["strategy_id"]})
    return hits


def _standard(db, day, hits):
    groups = defaultdict(set)
    for sym, r in hits.items():
        if name := r["industry"]:
            groups[("INDUSTRY", "IND:" + name, name)].add(sym)
    for r in rows(
        db,
        """SELECT symbol,level AS kind,sector_code AS code,sector_name AS label
        FROM sector_member_map WHERE trade_date=? AND level IN ('CONCEPT','INDUSTRY')
        AND symbol IN (SELECT unnest(?::VARCHAR[]))
        UNION SELECT symbol,'CONCEPT',theme_code,theme_name FROM theme_kpl_members WHERE theme_code NOT LIKE 'KPLLIB:%' AND trade_date=?
        AND symbol IN (SELECT unnest(?::VARCHAR[]))""",
        [day, list(hits), day, list(hits)],
    ):
        if r["code"] and r["label"]:
            groups[(r["kind"], r["code"].removeprefix("KPL:"), r["label"])].add(r["symbol"])
    return groups


def _actionable(db, day, stocks, cutoff_utc, *, live_only=False):
    versions = {}
    if not live_only:
        releases = rows(
            db,
            """SELECT trade_date, published_at, json_extract(payload, '$.versions') AS versions
               FROM strategy_close_archive WHERE trade_date=? AND ruleset=? AND published_at<=?""",
            [day, RULESET, cutoff_utc],
        )
        if releases and eligible_release(releases[0]["trade_date"], releases[0]["published_at"]):
            raw = releases[0]["versions"]
            versions = json.loads(raw) if isinstance(raw, str) else raw or {}

    def core(sid):
        spec = STRATEGY_BY_ID.get(sid, {"strategy_id": sid})
        return not published_spec(spec, versions.get(sid)).get("is_observation_demoted")

    return {s: r for s, r in stocks.items() if any(core(sid) for sid in r["strategies"])}


def strategy_clusters(db, day, *, minute=None, pulses=(), members=None, hits=None, live_only=False, cutoff_cn=None):
    live_only = live_only or str(day) == cn_time().date().isoformat()
    hits = strategy_hits(db, day, minute, live_only=live_only) if hits is None else hits
    if len(hits) < 2:
        return []
    facts = {r["subtheme_code"]: r for r in pulses}
    result = []

    def add(kind, code, name, symbols):
        stocks = sorted((hits[s] for s in symbols), key=lambda s: (-s["score"], s["symbol"]))
        pulse = facts.get(code, {})
        result.append(
            dict(
                cluster_code=code,
                cluster_name=name,
                cluster_kind=kind,
                stock_count=len(stocks),
                strategy_count=len({sid for stock in stocks for sid in stock["strategies"]}),
                avg_score=round(fmean(s["score"] for s in stocks), 2),
                symbols=[s["symbol"] for s in stocks],
                stocks=[{k: v for k, v in s.items() if k != "industry"} for s in stocks],
                has_catalyst=bool(pulse.get("catalyst_cnt_72h")),
                us_etf_symbol=BY_CODE[code].etf if code in BY_CODE else None,
                us_etf_ret_1d=observed(pulse.get("us_etf_ret_1d")),
                signal_tag="策略集群共振" if kind == "SUBTHEME" else "选股占比跃升",
            )
        )

    for code, pool in (members or constituents(db, day)).items():
        symbols = hits.keys() & set(pool)
        pulse = facts.get(code, {})
        if len(symbols) >= 3 or (
            len(symbols) >= 2
            and any(set(hits[s]["strategies"]) - {"consumer_dividend_rotation"} for s in symbols)
            and (pulse.get("red_ratio_pct") or 0) >= 58
            and (pulse.get("rs_1d_pct") or 0) >= 0.5
        ):
            add("SUBTHEME", code, BY_CODE[code].name, symbols)
    # Compare with the previous published session, never a later measurement of today.
    prior = rows(db, "SELECT max(trade_date) AS prev FROM strategy_daily_picks WHERE trade_date<?", [day])
    if prior and (prev := prior[0]["prev"]):
        cutoff_utc = observation_time(cutoff_cn).astimezone(UTC).replace(tzinfo=None)
        old = _actionable(db, prev, strategy_hits(db, prev, live_only=live_only), cutoff_utc)
        current = _actionable(db, day, hits, cutoff_utc, live_only=live_only)
        before = _standard(db, prev, old)
        if old and current:
            for key, symbols in _standard(db, day, current).items():
                share = len(symbols) / len(current)
                prior_share = len(before[key]) / len(old)
                if len(symbols) >= 4 and share >= max(prior_share * 1.5, prior_share + 0.03):
                    add(*key, symbols)
    return sorted(
        result, key=lambda r: (r["cluster_kind"] != "SUBTHEME", -r["stock_count"], r["cluster_code"])
    )
