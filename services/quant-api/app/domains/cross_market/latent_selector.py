"""Closed-session direction gates and independent, conditional latent stock selection."""

from collections import defaultdict
from statistics import fmean

from app.domains.market.pulse_fields import observed
from app.domains.market.tradability import CANDIDATE_SQL, directory_cutoff
from app.domains.sector.membership import strip_sector_prefix

from .flow_guard import CLEAN_MAIN_NET_SQL
from .members import dated_concepts
from .store import rows
from .theme_denylist import allowed_concept, mapped_subtheme

LABELS = {"WAVE1": "一浪初动", "WAVE2": "二波重启"}


def direction_gate(p, market_vr5):
    avg, rs, rs5, pre, rs20, red, vr = (
        observed(p.get(k))
        for k in ("avg_pct", "rs_1d_pct", "rs_5d_pct", "rs_5d_pre", "rs_20d_pct", "red_ratio_pct", "vol_ratio_5d")
    )
    if None in (avg, rs, rs5, pre, rs20, red, vr):
        return None
    strong = (avg >= 1.5 and rs >= 0.8 and red >= 60) or (rs >= 1.5 and red >= 65 and avg >= 0.8)
    rel = vr / max(market_vr5, 0.5)
    volume = vr >= 1.10 or (rel >= 1.10 and vr >= 0.95)
    inflow = (observed(p.get("mf_net_yi")) or 0) > 0
    if not (strong and volume and (inflow or (red >= 85 and rs >= 1.5))):
        return None
    if rs20 < 16 and pre < 10 and (rs20 >= 0 or rs5 >= 3.5):
        wave = "WAVE1"
    elif (
        rs20 >= 16
        and pre < 8
        and red >= 70
        and not ((avg <= -1 and red < 45) or (vr >= 1.5 and (avg < 1 or red < 55)) or (vr >= 2.4 and red < 75))
    ):
        wave = "WAVE2"
    else:
        return None
    overseas = (p.get("us_etf_ret_1d") or 0) >= 2 or (p.get("us_etf_ret_5d") or 0) >= 4
    score = (
        30
        + min(24, rs * 5)
        + (12 if max(vr, rel) >= 1.2 else 6)
        + 12 * inflow
        + 10 * ((p.get("zt_cnt") or 0) >= 1)
        + (12 if red >= 75 else 4)
        + 8 * ((p.get("rank_delta_3d") or 0) >= 3)
        + 6 * overseas
    )
    return wave, round(min(100, score), 2)


def _directions(db, day, curated):
    volumes = rows(
        db,
        """SELECT trade_date,sum(vol) AS v FROM screener_daily_snapshot
        WHERE trade_date<=? AND isfinite(vol) AND vol>0 AND close>0 AND isfinite(close)
        AND amount_yi>0 AND isfinite(amount_yi) AND upper(name) NOT LIKE '%ST%' AND name NOT LIKE '%退%'
        GROUP BY trade_date ORDER BY trade_date DESC LIMIT 6""",
        [day],
    )
    if len(volumes) < 6 or str(volumes[0]["trade_date"]) != day:
        return []
    market = volumes[0]["v"] / fmean(r["v"] for r in volumes[1:])
    concepts = dated_concepts(db, day, volumes[1]["trade_date"])
    ranked, triggered = [], set()
    for p in [*curated, *concepts]:
        dynamic = "sector_code" in p
        code = p["sector_code"] if dynamic else p["subtheme_code"]
        name = p["sector_name"] if dynamic else p.get("subtheme_name")
        if not name or not (gate := direction_gate(p, market)):
            continue
        wave, score = gate
        group = code
        if dynamic:
            group = mapped_subtheme(code, name) or strip_sector_prefix(code)
            if group in triggered or score < 62 or p["rs_1d_pct"] < 1.5 or not allowed_concept(name, p["member_count"]):
                continue
            score = round(score - 4, 2)
        else:
            triggered.add(code)
        ranked.append(
            dict(
                source="DYNAMIC_CONCEPT" if dynamic else "SUBTHEME_18",
                code=code,
                name=name,
                wave=wave,
                wave_label=LABELS[wave],
                dir_score=score,
                avg_pct=p["avg_pct"],
                rs_1d_pct=p["rs_1d_pct"],
                red_ratio_pct=p["red_ratio_pct"],
                mf_net_yi=observed(p.get("mf_net_yi")),
                members=p.get("members", []),
                picks=[],
                group=group,
            )
        )
    selected = {}
    for d in sorted(ranked, key=lambda r: (-r["dir_score"], -r["rs_1d_pct"], r["code"])):
        selected.setdefault(d.pop("group"), d)
        if len(selected) == 2:
            break
    return list(selected.values())


def _dna(prior, scale):
    """Newest first, excluding the signal bar. Follow-through and sealing use up to 40 sessions."""
    # Equal thresholds are inclusive. Round only after computing the full percentage.
    prior = [dict(r, pct_chg=round(r["pct_chg"], 10)) for r in prior]
    follow = [b["pct_chg"] for b, a in zip(prior, prior[1:], strict=False) if a["pct_chg"] >= 3 and a["close"] > a["open"]]
    seals = sum(r["sealed"] for r in prior)
    rate = seals / max(1, seals + sum(r["broken"] for r in prior))
    fades = noodles = big = 0
    positions = []
    recent = [r for r in prior if r["age"] <= 20]
    for r in recent:
        pct, c, h, o = r["pct_chg"], r["close"], r["high"], r["open"]
        retrace = round((h - c) * 100 / r["prev_close"], 10)
        shadow = round((h - max(o, c)) * 100 / max(o, c), 10)
        pos = round((c - r["low"]) / max(h - r["low"], 0.01), 10)
        healthy = scale > 1 and c > o and pct >= 2 * scale and pos >= 0.45 and not r["broken"] and retrace < 7 * scale
        if not healthy and (shadow >= 3 * scale or retrace >= 4.5 * scale):
            fades += 1
        noodles += pct <= -6 * scale or (retrace >= 7 * scale and pct < 0)
        if pct >= 1.5 and c > o:
            positions.append(pos)
            big += pct >= 4.5 and pos >= 0.65
    if not recent or fades / len(recent) > 0.30 or noodles > 1:
        return None
    score = (
        65
        + min(10, big * 2)
        + 5 * rate
        + max(-10, min(10, fmean(follow or [0]) * 3))
        + 10 * (fmean(positions or [0.5]) - 0.5)
        - fades / len(recent) * 80
        - noodles * 9
    )
    return max(5, min(98, score))


def _bars(db, day, symbols, cutoff_cn=None):
    history = defaultdict(list)
    for r in rows(
        db,
        f"""WITH dates AS (
        SELECT trade_date,row_number() OVER (ORDER BY trade_date DESC)-1 AS age
        FROM screener_daily_snapshot WHERE trade_date<=? GROUP BY trade_date ORDER BY trade_date DESC LIMIT 41
    ), risk AS (
        SELECT * FROM stock_fundamental_risk WHERE as_of_date<=?
        QUALIFY row_number() OVER (PARTITION BY symbol ORDER BY as_of_date DESC)=1
    ), eligible AS (
        SELECT symbol,{CLEAN_MAIN_NET_SQL} AS net FROM screener_daily_snapshot q
        JOIN daily_valuation USING(trade_date,symbol) JOIN stock_capital_flow_daily USING(trade_date,symbol)
        LEFT JOIN risk USING(symbol)
        WHERE trade_date=? AND symbol IN (SELECT unnest(?::VARCHAR[]))
          AND isfinite(circ_mv_yi) AND circ_mv_yi>=20 AND amount_yi>=1 AND isfinite(amount_yi)
          AND {CANDIDATE_SQL} AND trim(q.name)<>''
          AND NOT coalesce(is_suspended OR is_st_official OR major_risk_flag,false)
    )
    SELECT s.symbol,s.name,s.pct_chg,s.vol,s.amount_yi,s.open,s.low,s.close,s.high,s.prev_close,
           coalesce(a.adj_factor,s.adj_factor) AS factor,a.adj_factor IS NOT NULL AS official,age,net,coalesce(l.limit_type='u' AND NOT l.is_break,false) AS sealed,
           coalesce(l.is_break OR l.limit_type='ub',false) AS broken
    FROM screener_daily_snapshot s JOIN dates USING(trade_date) JOIN eligible USING(symbol)
    LEFT JOIN stock_adj_factors a USING(trade_date,symbol)
    LEFT JOIN limit_pool_history l USING(trade_date,symbol)
    WHERE net>0 AND isfinite(s.pct_chg) AND isfinite(s.vol) AND s.vol>0
      AND isfinite(s.high) AND isfinite(s.prev_close)
      AND isfinite(s.open) AND isfinite(s.low) AND isfinite(s.close) AND s.open>0
      AND s.high>=greatest(s.close,s.open) AND s.low<=least(s.close,s.open)
      AND s.low>0 AND s.prev_close>0 ORDER BY age""",
        [day, day, day, symbols, directory_cutoff(day, cutoff_cn)],
    ):
        history[r["symbol"]].append(r)
    return history


def _pick(bars, wave):
    if len(bars) < 7 or bars[6]["age"] != 6:
        return None
    r = bars[0]
    sym, pct = r["symbol"], round(r["pct_chg"], 10)
    if r["sealed"] or sym.startswith(("4", "8", "92", "200", "900")) or sym.endswith(".BJ"):
        return None
    wide = sym.startswith(("300", "301", "688", "689"))
    lo, hi = (2.5, 13.5) if wide else (1.5, 8.5)
    pos = (r["close"] - r["low"]) / max(0.01, r["high"] - r["low"])
    vr = r["vol"] / fmean(b["vol"] for b in bars[1:6])
    if not lo <= pct <= hi or round(pos, 10) < 0.6 or vr > 2.6:
        return None
    window = [b for b in bars if b["age"] < 20]
    if any(observed(b["factor"], positive=True) is None for b in window):
        return None
    # A unit snapshot factor can be a schema default. Never splice two adjustment series.
    if any(b["factor"] != 1 for b in window) and not all(b["official"] for b in window):
        if any(b["official"] or b["factor"] == 1 for b in window):
            return None
    # Equal factors can hide a missing split. Check every adjacent close to one cent.
    for newer, older in zip(window, window[1:], strict=False):
        expected = older["close"] * older["factor"] / newer["factor"]
        if not observed(expected, positive=True) or round(abs(newer["prev_close"] - expected), 10) > 0.01:
            return None
    closes = [b["close"] * b["factor"] for b in window]
    if not all(observed(c, positive=True) for c in closes):
        return None
    ret = round((closes[0] / closes[5] - 1) * 100, 10)
    pre = round((closes[1] / closes[6] - 1) * 100, 10)
    if pre >= 5 or ret > (18 if wave == "WAVE1" else 20):
        return None
    if wave == "WAVE2" and pre > 2:
        high = max(b["high"] * b["factor"] for b in bars[1:] if b["age"] <= 10)
        shrink = (
            len(bars) >= 9
            and bars[8]["age"] == 8
            and fmean(b["vol"] for b in bars[1:4]) <= 0.95 * fmean(b["vol"] for b in bars[4:9])
        )
        if round((high - closes[1]) * 100 / high, 10) < 2.5 and not shrink:
            return None
    dna = _dna(bars[1:], 2 if wide else 1)
    if dna is None:
        return None
    ratio = r["net"] / r["amount_yi"] * 100
    score = (
        min(16, ratio) * 1.5
        + (5 - pre) * 1.1
        + (pos - 0.55) * 20
        + (12 if 1.1 <= vr <= 2.2 else 4)
        + (dna - 50) * 0.35
        + 6 * (closes[0] >= fmean(closes))
    )
    strength = f"{ratio:.2f}%" if ratio >= 0.005 else "不足0.01%"
    reason = f"{LABELS[wave]}，主力净流入占成交额{strength}，收盘位于日内价格区间的{pos:.0%}处。"
    return dict(
        symbol=sym,
        name=r["name"],
        pct_chg=pct,
        amount_yi=r["amount_yi"],
        latent_selected=True,
        latent_wave=wave,
        latent_score=round(score, 2),
        latent_reason=reason,
    )


def select_latent(db, day, curated, pools, cutoff_cn=None):
    directions = _directions(db, day, curated)
    for d in directions:
        if d["source"] == "SUBTHEME_18":
            d["members"] = sorted(pools.get(d["code"], []))
    symbols = sorted({s for d in directions for s in d["members"]})
    bars = _bars(db, day, symbols, cutoff_cn) if symbols else {}
    ranked = []
    for i, d in enumerate(directions):
        for s in d["members"]:
            if pick := _pick(bars[s], d["wave"]):
                ranked.append((-pick["latent_score"], -pick["amount_yi"], s, i, pick))
    used = set()
    for _, _, sym, i, pick in sorted(ranked):
        if sym not in used and len(directions[i]["picks"]) < 3:
            directions[i]["picks"].append(pick)
            used.add(sym)
            if len(used) == 5:
                break
    return directions
