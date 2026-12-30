"""A private view of the shared auction, with no new market requests or writes."""

from collections import defaultdict
from copy import deepcopy
from datetime import date

from app.engines.call_auction.strategies import eval_r08_weak_to_strong_auction
from app.engines.call_auction.v6_micro import tail_evidence
from app.engines.call_auction.v6_scorer import order, score_stock
from app.engines.call_auction.v6_sector import causal_sectors
from app.utils.auction_observations import session_symbol

from .case_evidence import case_digest
from .scorer_version import RULES_VERSION
from .sector_members_helper import load_theme_members_for_date, venue_symbol
from .time_rules import prior_session, session_day


def historical_members(db, previous, contexts, ambiguous):
    mapping = {s[:6]: s for s in contexts if s[:6] not in ambiguous}
    members = load_theme_members_for_date(db, previous, code_to_sym=mapping, preserve_venue=True)
    ambiguous.update(
        m["symbol"][:6]
        for m in members
        if m["symbol"][:6] in mapping and mapping[m["symbol"][:6]] != m["symbol"]
    )
    return [
        m for m in members if m["symbol"][:6] not in ambiguous and mapping.get(m["symbol"][:6]) == m["symbol"]
    ]


def coverage(pool, features, tails, pre, main):
    times = [t for r in tails.values() for t in r["_micro"]["times"]]

    def stats(rows):
        symbols = [r["symbol"] for r in rows[:30]]
        n = sum(tails[s]["_micro"]["comparable"] for s in symbols)
        return dict(symbols=symbols, count=n, total=len(symbols), rate=n / len(symbols) if symbols else None)

    return dict(
        shortlist=pool,
        covered=sorted(set(features).intersection(pool)),
        comparable=sorted(s for s, r in tails.items() if r["_micro"]["comparable"]),
        shadow_ambush={
            r["symbol"]: r["_micro"]["shadow_ambush_adj"]
            for r in main[:30]
            if r["tail_pattern"] == "TAIL_AMBUSH"
        },
        frame_range=[min(times), max(times)] if times else [],
        missing_reason={
            s: r["_micro"]["missing_reason"] for s, r in tails.items() if r["_micro"]["missing_reason"]
        },
        pre_top30=stats(pre),
        main_top30=stats(main),
    )


def select_v6(db, td, previous, contexts, valuation, stage, params, meta, pool, features, r09):
    if not previous or previous != prior_session(td) or not session_day(date.fromisoformat(td)):
        return [], [], {}, {"themes": [], "sym_themes": {}}
    rows = meta.get("raw_rows", [])
    risks = {
        r["symbol"]: r
        for r in db.fetchall_dicts("SELECT * FROM stock_fundamental_risk WHERE as_of_date=?", [previous])
    }
    names = defaultdict(set)
    for sym in (*contexts, *risks, *valuation, *(r["symbol"] for r in rows)):
        if venue := venue_symbol(sym):
            names[venue[:6]].add(venue)
    ambiguous = {k for k, v in names.items() if len(v) > 1} | set(meta.get("ambiguous", ()))
    rows = sorted(
        (r for r in rows if r["symbol"][:6] not in ambiguous and session_symbol(r, td) == r["symbol"]),
        key=lambda r: r["symbol"],
    )
    members = historical_members(db, previous, contexts, ambiguous)
    rows = [r for r in rows if r["symbol"][:6] not in ambiguous]
    sectors = causal_sectors(rows, members)
    frames = meta.get("frames", {})
    shared = {s: features[s] for s in pool if s in features}
    raw_ticks = meta.get("ticks", {})
    # Retain r08's native 25/26 boundary, but no fallback memberships or unverified seals.
    resonance = {
        c["symbol"]
        for c in eval_r08_weak_to_strong_auction(
            deepcopy([r for r in rows if not r.get("_display_only")]),
            sector_result=deepcopy(sectors),
            fd_map=deepcopy(frames),
            prev_ctx=deepcopy(contexts),
            valuation_map=deepcopy(valuation),
            emotion_stage=stage,
            tick_features_map=deepcopy(shared),
            params=deepcopy(params),
            limit=25,
        )
    }
    pre, main, bells, tails = [], [], [], {}
    observations = {}
    covered = set(pool)
    for row in r09:
        sym = row["symbol"]
        tail = tail_evidence(sym, raw_ticks.get(sym, []), features.get(sym), in_pool=sym in covered)
        score = round(max(0, min(100, row["hunter_score"] + tail["tail_v6"])), 1)
        observations[sym] = dict(
            row,
            **tail,
            tail_summary="",
            strategy_tags=["r09_anti_nuke"],
            hunter_score=score,
            score=score,
            scorer_version="v6",
            hunter_grade="A" if score >= 70 and not tail["tail_hard_block"] else "B",
            verdict_tier="WATCH",
            is_observation=True,
            main_pool_rank=None,
        )
    for row in rows:
        sym = row["symbol"]
        tail = tail_evidence(sym, raw_ticks.get(sym, []), features.get(sym), in_pool=sym in covered)
        tails[sym] = tail
        args = (
            row,
            td,
            previous,
            contexts.get(sym, {}),
            risks.get(sym),
            valuation.get(sym, {}).get("circ_mv_yi"),
            sectors,
            stage,
            resonance,
            frames.get(sym, {}),
        )
        item = score_stock(*args, tail)
        if tail["tail_v6"] or tail["tail_hard_block"]:
            baseline = score_stock(*args, tail_evidence(sym, []))
        else:
            baseline = item
        if baseline and baseline.get("main_pool_eligible") and not row.get("_display_only"):
            pre.append(baseline)
        if not item:
            continue
        if item["is_observation"]:
            observations[sym] = item
        elif item.get("is_locked_yizi"):
            bells.append(item)
        elif not row.get("_display_only"):
            main.append(item)
    main.sort(key=order)
    pre.sort(key=order)
    for rank, item in enumerate(main, 1):
        item["main_pool_rank"] = rank
        observations.pop(item["symbol"], None)
    bells.sort(key=lambda c: (-c["_frames"].get("ztwme_0925", 0), -c["auc_amt"], c["symbol"]))
    aux = dict(
        scorer_version="v6",
        rules_version=RULES_VERSION,
        observation_items=list(observations.values()),
        recoverable_original=bool(bells or main),
        _prev_td=previous,
        _coverage=coverage(pool, features, tails, pre, main),
        _r08={"params": params, "version": case_digest(params), "symbols": sorted(resonance)},
    )
    return main[:30], bells[:10], aux, sectors
