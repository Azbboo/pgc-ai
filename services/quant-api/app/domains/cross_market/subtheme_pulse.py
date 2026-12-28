"""Equal-weight daily subtheme returns against the median A share, using only the dated universe."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import UTC, date, datetime, time, timedelta
from math import prod
from statistics import fmean, median

from app.domains.cross_market.flow_guard import CLEAN_MAIN_NET_SQL
from app.domains.intel.public_versions import VISIBLE_PUBLIC_SQL
from app.domains.market import sessions
from app.domains.market.pulse_fields import observed

from .clocks import cn_time, observation_time
from .latent_selector import select_latent
from .members import constituents
from .store import rows, upsert
from .strategy_clusters import strategy_hits
from .subtheme_catalog import CATALOG, match_codes
from .us_trends import us_trends

STAGES = {
    "EARLY_IGNITION": "初动潜伏",
    "FERMENTING": "主线发酵",
    "CROWDED": "高位拥挤",
    "NEUTRAL": "轮动观察",
}


def is_second_wave(p):
    return p["stage"] == "FERMENTING" and (p.get("rs_20d_pct") or 0) >= 16


def active_subtheme(p):
    return p["stage"] == "EARLY_IGNITION" or (
        p["stage"] == "FERMENTING" and ((p.get("strategy_cluster_cnt") or 0) >= 3 or is_second_wave(p))
    )


def classify(p, previous_flow=None, *, rs5_pre=None):
    avg, rs20 = p["avg_pct"], p["rs_20d_pct"]
    if avg is None or rs20 is None:
        return "NEUTRAL", 0, ["行情样本不足，等待确认"]
    rank, flow = p["rank_delta_3d"] or 0, p["mf_net_yi"] or 0
    news, hits = p["catalyst_cnt_72h"] or 0, p["strategy_cluster_cnt"] or 0
    red = p["red_ratio_pct"] or 0
    strong = avg >= 1.5 or ((p["rs_1d_pct"] or 0) >= 1.2 and red >= 58)
    quiet = (
        ((flow > 0 and (previous_flow or 0) > 0) or rank >= 4) and (hits >= 3 or news >= 2) and avg >= -0.5
    )
    evidence = [
        (rank >= 3, 10, f"三日排名上升{rank}位"),
        ((p["vol_ratio_5d"] or 0) >= 1.15, 10, "成交量温和放大"),
        (flow > 0, 10, "主力资金净流入"),
        (hits >= 3, 15, f"策略集中选出{hits}只"),
        (news >= 1, 10, f"近三日有{news}条消息催化"),
        ((p["us_etf_ret_1d"] or 0) >= 2 or (p["us_etf_ret_5d"] or 0) >= 4, 10, "隔夜美股同行走强"),
    ]
    reasons = [text for yes, _, text in evidence if yes]
    score = min(100, 30 * strong + 20 * quiet + 10 * (red >= 58) + sum(w for yes, w, _ in evidence if yes))
    if rs20 >= 16:
        vr5 = p["vol_ratio_5d"] or 0
        rs5_ref = rs5_pre if rs5_pre is not None else p.get("rs5_pre")
        if rs5_ref is None:
            rs5_ref = p["rs_5d_pct"] or 0
        pre_overextended = rs5_ref >= 8.0
        intraday_distribution = (
            (avg <= -1.0 and red < 45)
            or (vr5 >= 1.5 and (avg < 1.0 or red < 55))
            or (vr5 >= 2.4 and red < 75)
        )
        wave2_reignite = (
            strong
            and red >= 75
            and not pre_overextended
            and not intraday_distribution
            and (flow > 0 or hits >= 3 or red >= 90)
        )
        if wave2_reignite:
            return "FERMENTING", score, ["近二十日累计偏强，短线回调降温后二次放量共振", *reasons]
        return "CROWDED", score, ["近二十日超额达到十六个百分点，注意拥挤", *reasons]
    if strong and red >= 70 and (p["rs_5d_pct"] or 0) >= 6 and (p["zt_cnt"] or 0) >= 2:
        return "FERMENTING", score, ["五日超额领先，涨停扩散", *reasons]
    if (strong and reasons) or quiet:
        return "EARLY_IGNITION", score, ["盘面明显转强" if strong else "低位蓄势", *reasons]
    return "NEUTRAL", score, reasons or ["等待量价确认"]


def catalyst_snapshot(db, day, at, *, required=False):
    """One ordered view of the version, visibility clocks and all fields used for matching."""
    end = at.astimezone(UTC).replace(tzinfo=None)
    sql = f"""SELECT item_id,content_hash,released_at,first_seen,created_at,title,summary,themes_json
              FROM ({VISIBLE_PUBLIC_SQL}) stories WHERE materiality_passed ORDER BY item_id"""
    params = [day, end - timedelta(hours=72), end, end]
    return db.fetchall_dicts(sql, params) if required else rows(db, sql, params)


def catalyst_counts(db, day, at, *, stories=None):
    result = Counter()
    for r in catalyst_snapshot(db, day, at) if stories is None else stories:
        result.update(match_codes(" ".join(str(r[k] or "") for k in ("title", "summary", "themes_json"))))
    return result


def _compound(values):
    return (prod(1 + x / 100 for x in values) - 1) * 100


def _history(db, day, pool, *, closed=True):
    bench = rows(
        db,
        """SELECT trade_date,median(pct_chg) AS pct FROM screener_daily_snapshot
        WHERE trade_date<=? AND isfinite(pct_chg) AND close>0 AND amount_yi>0
          AND upper(name) NOT LIKE '%ST%' AND name NOT LIKE '%退%'
        GROUP BY trade_date ORDER BY trade_date DESC LIMIT 20""",
        [day],
    )
    dates = [str(r["trade_date"]) for r in bench]
    if not dates or dates[0] != str(day):
        return [], {}, []
    by_day = defaultdict(dict)
    for r in rows(
        db,
        f"""SELECT s.trade_date,s.symbol,s.name,s.pct_chg,s.amount_yi,s.vol,
            {CLEAN_MAIN_NET_SQL} AS flow,l.symbol IS NOT NULL AS sealed
        FROM screener_daily_snapshot s
        LEFT JOIN (SELECT * FROM stock_capital_flow_daily WHERE trade_date < ? OR ?) f USING(trade_date,symbol)
        LEFT JOIN (SELECT symbol,trade_date,limit_type,is_break FROM limit_pool_history) l ON l.symbol=s.symbol AND l.trade_date=s.trade_date
           AND l.limit_type='u' AND l.is_break=FALSE
        WHERE s.trade_date BETWEEN ? AND ? AND s.symbol IN (SELECT unnest(?::VARCHAR[]))
          AND isfinite(s.pct_chg) AND isfinite(s.amount_yi) AND s.amount_yi>0 AND s.close>0
          AND upper(s.name) NOT LIKE '%ST%' AND s.name NOT LIKE '%退%'""",
        [day, closed, dates[-1], day, sorted(pool)],
    ):
        by_day[str(r["trade_date"])][r["symbol"]] = r
    return dates, by_day, [r["pct"] for r in bench]


def _sum(group, key):
    data = [v for r in group if (v := observed(r[key])) is not None]
    return round(sum(data), 5) if data else None


def _series(dates, history, pool):
    groups = [[history[d][s] for s in pool if s in history[d]] for d in dates]
    return groups, [fmean(r["pct_chg"] for r in group) if group else None for group in groups]


def _prior_rs5(avg, bench):
    if len(avg) >= 6 and len(bench) >= 6 and None not in avg[1:6] and None not in bench[1:6]:
        return observed(round(_compound(avg[1:6]) - _compound(bench[1:6]), 4))
    return None


def _classify_pulse(p, previous_flow, rs5_pre):
    p["stage"], p["early_ignition_score"], reasons = classify(p, previous_flow, rs5_pre=rs5_pre)
    p["signal_reasons_json"] = json.dumps(reasons, ensure_ascii=False)


def recheck_pulse_hits(db, day, data, *, minute):
    """Revalidate only the strategy evidence of a live read, leaving the publication intact."""
    linked = [p for p in data if p["strategy_cluster_cnt"]]
    if not linked:
        return
    hits = strategy_hits(db, day, minute, live_only=True)
    for p in linked:
        original = set(json.loads(p["strategy_cluster_symbols_json"] or "[]"))
        remaining = original.intersection(hits)
        if remaining == original and len(remaining) == p["strategy_cluster_cnt"]:
            continue
        p["strategy_cluster_cnt"] = len(remaining)
        p["strategy_cluster_symbols_json"] = json.dumps(sorted(remaining))


def pulse_cutoff(day, at):
    return min(cn_time(at), datetime.combine(date.fromisoformat(str(day)), time(17, 30), sessions.CN))


def compute_pulses(db, day, *, cutoff_cn=None, live_only=False, stories=None):
    day = str(day)
    today = date.fromisoformat(day)
    now = cn_time()
    at = min(now, pulse_cutoff(day, cutoff_cn or now))
    if at.date() != today or at.time() < time(9, 30):
        return []
    live = at.time() < time(15)
    # A historical minute cannot be reconstructed from the mutable end-of-day file.
    if live and (now - at).total_seconds() > 300:
        return []
    members = constituents(db, day)
    dates, history, bench = _history(db, day, set().union(*members.values()), closed=not live)
    if not dates:
        return []
    news = catalyst_counts(db, day, at, stories=stories)
    hits = strategy_hits(db, day, at.strftime("%H:%M") if live else None, live_only=live_only)
    trends = {t["subtheme_code"]: t for t in us_trends(db, day, at)}
    output, prior, pre_rs5 = [], {}, {}
    for t in CATALOG:
        pool = members[t.code]
        series, avg = _series(dates, history, pool)
        group = series[0]
        flows = [_sum(g, "flow") for g in series[:5]]
        volumes = [_sum(g, "vol") for g in series[:6]]
        prior[t.code] = flows[1] if len(flows) > 1 else None
        pre_rs5[t.code] = _prior_rs5(avg, bench)
        excess = {}
        for n in (1, 5, 20):
            value = None
            if len(avg) >= n and None not in avg[:n]:
                value = observed(round(_compound(avg[:n]) - _compound(bench[:n]), 4))
            excess[f"rs_{n}d_pct"] = value
        size = len(group)
        advanced = sum(r["pct_chg"] > 0 for r in group)
        ratio = None
        if len(volumes) == 6 and None not in volumes and min(volumes[1:]) > 0:
            ratio = observed(round(volumes[0] / fmean(volumes[1:]), 4))
        flow5 = round(sum(flows), 5) if len(flows) == 5 and None not in flows else None
        cluster = sorted(hits.keys() & set(pool))
        us = trends[t.code]
        ordered = sorted(group, key=lambda r: (-r["pct_chg"], -r["amount_yi"], r["symbol"]))
        top = [{k: r[k] for k in ("symbol", "name", "pct_chg", "amount_yi")} for r in ordered]
        output.append(
            dict(
                trade_date=day,
                subtheme_code=t.code,
                subtheme_name=t.name,
                member_count=size,
                adv_count=advanced,
                red_ratio_pct=round(100 * advanced / size, 2) if size else None,
                avg_pct=round(avg[0], 4) if size else None,
                **excess,
                median_pct=round(median(r["pct_chg"] for r in group), 4) if size else None,
                amount_yi=_sum(group, "amount_yi"),
                vol_ratio_5d=ratio,
                mf_net_yi=flows[0],
                mf_net_5d_yi=flow5,
                zt_cnt=sum(r["sealed"] for r in group),
                strategy_cluster_cnt=len(cluster),
                strategy_cluster_symbols_json=json.dumps(cluster),
                catalyst_cnt_72h=news[t.code],
                us_etf_symbol=t.etf,
                us_trade_date=us["us_trade_date"],
                us_etf_ret_1d=us["ret_1d"],
                us_etf_ret_5d=us["ret_5d"],
                us_etf_ret_20d=us["ret_20d"],
                top_members_json=json.dumps(top, ensure_ascii=False),
                updated_at=at.astimezone(UTC).replace(tzinfo=None),
            )
        )
    ranks = (
        {
            r["subtheme_code"]: r["rank_today"]
            for r in rows(
                db, "SELECT subtheme_code,rank_today FROM subtheme_daily_pulse WHERE trade_date=? AND updated_at<=?",
                [dates[3], at.astimezone(UTC).replace(tzinfo=None)],
            )
        }
        if len(dates) >= 4
        else {}
    )
    output.sort(key=lambda p: (p["avg_pct"] is None, -(p["avg_pct"] or 0), p["subtheme_code"]))
    for rank, p in enumerate(output, 1):
        code = p["subtheme_code"]
        p["rank_today"] = rank if p["member_count"] else None
        p["rank_delta_3d"] = ranks[code] - rank if ranks.get(code) and p["member_count"] else None
        _classify_pulse(p, prior[code], pre_rs5[code])
    return output


def _member_history(db, day, data, *, closed=True):
    top = {}
    for p in data:
        try:
            group = json.loads(p.get("top_members_json") or "[]")
        except (TypeError, ValueError):
            group = []
        top[p["subtheme_code"]] = [
            m for m in group if isinstance(m, dict) and isinstance(m.get("symbol"), str)
        ] if isinstance(group, list) else []
    pools = {k: [r["symbol"] for r in group] for k, group in top.items()}
    dates, history, bench = _history(db, day, set().union(*pools.values()), closed=closed)
    return top, pools, dates, history, bench


def reconcile_flows(db, day, data, *, closed):
    """Validate a publication in memory using its own dated membership, never today's directory."""
    _, pools, dates, history, bench = _member_history(db, day, data, closed=closed)
    for p in data:
        groups, avg = _series(dates[:6], history, pools[p["subtheme_code"]])
        flows = [_sum(group, "flow") for group in groups[:5]]
        # Until the close only the timestamped publication can attest to today's value.
        if not closed:
            published = observed(p["mf_net_yi"])
            turnover = observed(p["amount_yi"])
            size = p["member_count"]
            if published is not None and (
                (turnover is not None and abs(published) > turnover)
                or (size is not None and abs(published) > 500 * size)
            ):
                published = None
            flows[:1] = [published]
        one = flows[0] if flows else None
        five = round(sum(flows), 5) if len(flows) == 5 and None not in flows else None
        changed = (one, five) != (p["mf_net_yi"], p["mf_net_5d_yi"])
        p.update(mf_net_yi=one, mf_net_5d_yi=five)
        # Legacy stage-only rows lack the market inputs. For complete rows always
        # rebuild yesterday's evidence, even when the five-day total is unavailable.
        if changed or (p["avg_pct"] is not None and p["rs_20d_pct"] is not None):
            _classify_pulse(p, flows[1] if len(flows) > 1 else None, _prior_rs5(avg, bench))


def latent_directions(db, day, data, cutoff_cn=None):
    if not day:
        return []
    at = observation_time(cutoff_cn)
    day = str(day)
    if day > str(at.date()) or (day == str(at.date()) and at.time() < time(15)):
        return []
    top, pools, dates, history, bench = _member_history(db, day, data)
    curated = []
    for p in data:
        code = p["subtheme_code"]
        groups, avg = _series(dates[:6], history, pools[code])
        flow = _sum(groups[0], "flow") if groups else None
        curated.append(dict(p, rs_5d_pre=_prior_rs5(avg, bench), mf_net_yi=flow))
    selected = select_latent(db, day, curated, pools, cutoff_cn=at)
    picks = {(d["code"], r["symbol"]): r for d in selected if d["source"] == "SUBTHEME_18"
             for r in d["picks"]}
    for p in data:
        code = p["subtheme_code"]
        for r in top[code]:
            for key in ("latent_selected", "latent_score", "latent_wave", "latent_reason"):
                r.pop(key, None)
            r.update(picks.get((code, r["symbol"]), {}))
        p["top_members_json"] = json.dumps(top[code], ensure_ascii=False)
    return selected


def refresh_pulses(db, day, *, cutoff_cn=None, latent_out=None, commit=True, stories=None):
    data = compute_pulses(db, day, cutoff_cn=cutoff_cn, stories=stories)
    selected = latent_directions(db, day, data, cutoff_cn)
    if latent_out is not None:
        latent_out.extend(selected)
    if commit:
        upsert(db, "subtheme_daily_pulse", data)
    return data
