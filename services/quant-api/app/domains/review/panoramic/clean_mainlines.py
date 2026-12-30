"""Dated, read-only membership and leadership, shared by both review paths."""

from collections import defaultdict
from datetime import UTC
from statistics import fmean

from app.domains.cross_market.store import rows
from app.domains.cross_market.subtheme_catalog import BY_CODE, CATALOG
from app.domains.cross_market.theme_denylist import allowed_concept
from app.domains.market.sessions import recent_sessions
from app.domains.sector.sector_source import CAUSAL_SECTOR_SQL
from app.engines.seat_authenticity import classify_theme_multiday
from app.utils.market_symbols import normalize_symbol

from .focus_qualification import STAGES, cutoff, index_regime, number, observed_market
from .ladder_and_noodles import _compose_theme_battle_summary, _dissect_theme_roles


def continuation(pulse, stage_key, metrics, index):
    if pulse.get("stage") != "CROWDED" or stage_key not in STAGES - {"ice", "ebb"} or index == "BEAR":
        return False
    dt = number(metrics.get("dt_cnt", metrics.get("dt_count")))
    rs, red, zt, avg, vr = (
        number(pulse.get(k)) for k in ("rs_1d_pct", "red_ratio_pct", "zt_cnt", "avg_pct", "vol_ratio_5d")
    )
    net = pulse.get("mf_net_yi")
    return (
        None not in (dt, rs, red, zt, avg, vr)
        and 0 <= dt < 35
        and int(dt) == dt
        and rs >= 1.2
        and 60 <= red <= 100
        and zt >= 0
        and (zt >= 2 or avg >= 2)
        and vr > 0
        and not (vr >= 2.4 and red < 75)
        and not (vr >= 1.5 and (avg < 1 or red < 55))
        and not (vr >= 1.8 and avg < 1.5)
        and (red >= 65 if net is None else number(net) is not None and net >= 0)
    )


def libraries(records):
    by_code = defaultdict(set)
    for row in records:
        code = row["theme_code"]
        if row["source"] == "kpl_lib" and code.startswith("KPLLIB:"):
            by_code[code].add(normalize_symbol(row["symbol"]))
    return by_code


def membership(db, day, active, concepts):
    libs = libraries(
        rows(
            db,
            """SELECT DISTINCT theme_code,symbol,source FROM theme_kpl_members
            WHERE trade_date=? AND source='kpl_lib' AND starts_with(theme_code,'KPLLIB:')""",
            [day],
        )
    )
    by_code = defaultdict(set)
    for r in rows(
        db, """SELECT sector_code,symbol FROM sector_member_map WHERE trade_date=? AND level='CONCEPT'""", [day]
    ):
        by_code[r["sector_code"].removeprefix("KPL:")].add(normalize_symbol(r["symbol"]))
    import json

    for r in rows(db, "SELECT theme_symbol,symbols_json FROM theme_members_cache WHERE trade_date=?", [day]):
        code = r["theme_symbol"].removeprefix("KPL:")
        try:
            pool = json.loads(r["symbols_json"])
            if isinstance(pool, list):
                by_code[code] = {normalize_symbol(s) for s in pool if isinstance(s, str)}
        except (TypeError, ValueError):
            by_code[code] = set()
    narrow = {}
    counts = {}
    for code, rec in concepts.items():
        pool = by_code.get(code.removeprefix("KPL:"), set())
        if allowed_concept(rec["sector_name"], len(pool)) and allowed_concept(rec["sector_name"], rec["member_count"]):
            narrow[code] = pool & active
            counts[code] = len(pool)
    branches = {}
    clean = {}
    for theme in CATALOG:
        anchors = {sym for sym in active if sym[:6] in theme.anchors}
        source = [libs["KPLLIB:" + k] for k in theme.kpl_theme_ids]
        counts[theme.code] = len(set().union(*source))
        pool = set().union(*(members for members in source if 0 < len(members) <= 250))
        branches[theme.code] = set().union(
            *(members for code, members in narrow.items() if code.removeprefix("KPL:") in theme.concept_symbols)
        )
        clean[theme.code] = anchors | ((pool & active) or branches[theme.code])
    return clean, narrow, counts, branches


def nomination(clean, pulses, stage, metrics, index):
    codes = frozenset(
        r["subtheme_code"] for r in pulses if r["subtheme_code"] in BY_CODE and continuation(r, stage, metrics, index)
    )
    return dict(
        clean_members_by_code={k: sorted(v) for k, v in clean.items()},
        continuation_codes=sorted(codes),
        continuation_reasons={k: "主升延续·" + BY_CODE[k].name for k in codes},
    )


def owner_map(lines, pools, branches):
    choices = defaultdict(list)
    for rank, line in enumerate(lines):
        code = line["theme_symbol"]
        theme = BY_CODE.get(code)
        for s in pools[code]:
            anchor = bool(theme and s[:6] in theme.anchors)
            narrow = not theme or s in branches.get(code, ())
            choices[s].append((not anchor, not narrow, rank, s, code))
    return {s: min(options)[-1] for s, options in choices.items()}


def eligible_line(line):
    return (
        line["tier_tag"] != "超跌反抽"
        and line["trend_pos"] != "下降通道"
        and (line["pct_chg"] > 0 or line["zt_count"] >= 2)
    )


def history_stats(history, days):
    def total(key, window):
        values = [number(history.get(d, {}).get(key)) for d in window]
        return sum(values) if None not in values else None

    five = days[-5:]
    return dict(
        cum_5d_pct=total("avg_pct", five) if len(five) == 5 else None,
        cum_10d_pct=total("avg_pct", days) if len(days) == 10 else None,
        prior_4d_pct=total("avg_pct", five[:-1]) if len(five) == 5 else None,
        prior_9d_pct=total("avg_pct", days[:-1]) if len(days) == 10 else None,
        net_5d_yi=total("mf_net_yi", five) if len(five) == 5 else None,
        top_days_5d=sum(0 < (number(history.get(d, {}).get("rank_today")) or 99) <= 10 for d in five),
    )


def build_lines(db, day, header, sealed, broken, *, at=None):
    days = recent_sessions(day, 10)
    market = observed_market(db, day)
    active = {s for s, f in market.items() if f["tradable"]}
    hist = defaultdict(dict)
    until = min(cutoff(day), at.astimezone(UTC).replace(tzinfo=None)) if at else cutoff(day)
    for row in rows(
        db,
        """SELECT * FROM subtheme_daily_pulse WHERE trade_date BETWEEN ? AND ?
          AND updated_at<=? AND (us_trade_date IS NULL OR us_trade_date<trade_date)
          ORDER BY trade_date,subtheme_code""",
        [days[0], day, until],
    ):
        hist[row["subtheme_code"]][str(row["trade_date"])] = row
    pulses = [d[day] for k, d in hist.items() if day in d and k in BY_CODE]
    concepts = {}
    for r in rows(
        db,
        f"""SELECT * FROM sector_universe_daily WHERE level='CONCEPT'
            AND {CAUSAL_SECTOR_SQL} AND trade_date BETWEEN ? AND ? ORDER BY trade_date,sector_code""",
        [days[0], day],
    ):
        if allowed_concept(r["sector_name"], r["member_count"]):
            hist[r["sector_code"]][str(r["trade_date"])] = r
            if str(r["trade_date"]) == day:
                concepts[r["sector_code"]] = r
    clean, narrow, counts, branches = membership(db, day, active, concepts)
    index = index_regime(db, day)
    inputs = nomination(clean, pulses, header["stage_key"], header["pulse_metrics"], index)
    candidate_lines = []
    themes = []
    stats = {}
    pools = clean | narrow
    for code, members in pools.items():
        if not members or day not in hist[code]:
            continue
        row = hist[code][day]
        theme = BY_CODE.get(code)
        continuing = code in inputs["continuation_codes"]
        if theme and row.get("stage") not in {"EARLY_IGNITION", "FERMENTING"} and not continuing:
            continue
        name = theme.name if theme else row["sector_name"]
        avg = number(row["avg_pct"])
        if avg is None:
            continue
        zt = len(members & sealed.keys())
        net = number(row.get("mf_net_yi"))
        strength = number(row.get("early_ignition_score" if theme else "resonance_score"))
        if strength is None:
            strength = fmean(market[s]["pct_chg"] for s in members)
        stats[code] = h = history_stats(hist[code], days)
        valid = h["cum_10d_pct"] is not None
        cls = classify_theme_multiday(
            theme_name=name,
            pct_today=avg,
            main_net_today_yi=net or 0,
            zt_count=zt,
            has_multi_board=any((sealed.get(s, {}).get("limit_times") or 0) >= 2 for s in members),
            has_history=valid,
            **{k: v or 0 for k, v in h.items()},
        )
        h.update(evidence_text=cls["evidence_text"], coverage_note="" if valid else "近十日记录不足，未确认多头趋势。")
        themes.append(
            dict(theme_symbol=code, theme_name=name, pct_chg=avg, main_net_amount=None if net is None else net * 1e8)
        )
        line = dict(
            theme_symbol=code,
            theme_name=name,
            tier_tag=cls["tier_tag"],
            trend_pos=cls["trend_pos"],
            trend_evidence=h,
            pct_chg=avg,
            main_net_yi=net,
            zt_count=zt,
            strength=strength,
            catalyst_reason="尚无可核对的催化消息",
            raw_member_count=counts[code],
            clean_member_count=len(members),
            evidence_tier=1 if continuing else 0 if theme else 2,
            valid_coverage_ok=valid,
            strength_source="细分赛道" if theme else "当日窄概念",
            mainline_continuation=continuing,
            roles=[],
        )
        if eligible_line(line):
            candidate_lines.append(line)
    lines = sorted(
        candidate_lines,
        key=lambda x: (x["evidence_tier"], not x["valid_coverage_ok"], -x["strength"], x["theme_symbol"]),
    )[:4]
    owners = owner_map(lines, pools, branches)
    members = {code: sorted(pool) for code, pool in narrow.items()}
    for i, line in enumerate(lines, 1):
        code = line["theme_symbol"]
        line["rank"] = i
        members[code] = sorted(s for s in pools[code] if owners[s] == code)
        for s in members[code]:
            market[s].update(mainline_tag=line["theme_name"], theme_code=code)
    return dict(
        market=market,
        index=index,
        lines=lines,
        members=members,
        original_members={k: sorted(v) for k, v in pools.items()},
        inputs=inputs,
        pulses=pulses,
        themes=themes,
        history=stats,
        broken=broken,
    )


def assign_roles(state, facts, sealed, stage):
    for i, line in enumerate(state["lines"]):
        pool = [facts[s] for s in state["members"][line["theme_symbol"]] if s in facts and not facts[s].get("hard")]
        roles = _dissect_theme_roles(pool, sealed, state["broken"], stage=stage)
        line.update(
            roles=roles,
            battle_summary=_compose_theme_battle_summary(
                line["theme_name"], i, roles, line["pct_chg"], line["tier_tag"], line["trend_pos"]
            ),
        )
        for role in roles:
            facts[role["symbol"]]["role"] = role["role"]
