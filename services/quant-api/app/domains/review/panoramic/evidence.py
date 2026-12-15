"""Dated observations used by both local and connected post-market reviews."""
from __future__ import annotations

from statistics import fmean
from typing import Any

from app.domains.market.emotion_cycle import reading
from app.domains.market.emotion_observations import count, percent, rate
from app.domains.market.emotion_observations import local_days as local_days
from app.domains.market.pulse_fields import observed
from app.services.market_data_service import normalize_symbol
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float

Row = dict[str, Any]


def metric(raw: object, *, scale: float = 1, digits: int = 1) -> float | None:
    n = observed(raw)
    return round(n / scale, digits) if n is not None else None


def connected_day(iso: str, er: Row) -> Row:
    zt, brk = count(er.get("u5")), count(er.get("u12"))
    broken = rate(er.get("fp108"))
    if broken is None and zt is not None and brk is not None:
        broken = percent(brk, zt + brk)
    return {
        "iso": iso, "up_count": count(er.get("s2")), "down_count": count(er.get("s6")),
        "flat_count": count(er.get("s10")), "zt_count": zt, "dt_count": count(er.get("d3")),
        "break_count": brk, "break_rate_pct": broken, "max_board": count(er.get("l17")),
        "big_noodle_count": count(er.get("deep_retrace_count")),
        "l2_up_rate": rate(er.get("l2up_rate")), "l1_to_2_rate": rate(er.get("l21")),
        "turnover_yi": metric(observed(er.get("am"), positive=True), scale=1e8),
        "turnover_diff_yi": metric(er.get("am_diff"), scale=1e8),
        "main_net_yi": metric(er.get("mf_main"), scale=1e8),
        "one_word_count": count(er.get("owfd_0925_count")),
        "one_word_yi": metric(er.get("owfd_0925"), scale=1e8),
    }


def reconcile_connected_days(
    observations: list[Row], local: list[Row], *, target: str, sealed_max_board: int,
) -> list[Row]:
    """Align like-dated evidence before classification, without changing either source."""
    archive = {row["iso"]: row for row in local}
    fields = (
        "zt_count", "dt_count", "max_board", "break_count", "break_rate_pct",
        "l2_up_rate", "big_noodle_count", "published",
    )
    result = []
    previous = None
    for observation in sorted(observations, key=lambda row: row["iso"]):
        iso = observation["iso"]
        if iso > target:
            break
        day = observation.copy()
        record = archive.get(iso, {})
        if record.get("published") or record.get("_verified"):
            day.update({k: record[k] for k in fields if record.get(k) is not None})
            for key, pool in (("zt_count", "_pool_zt"), ("dt_count", "_pool_dt")):
                if record.get(key) is None and record.get(pool) is not None:
                    day[key] = record[pool]
            amount = observed(record.get("turnover_yi"), positive=True)
            if amount is not None:
                day["turnover_yi"] = amount
        if iso == target and sealed_max_board > (day.get("max_board") or 0):
            day["max_board"] = sealed_max_board
        current = observed(day.get("turnover_yi"), positive=True)
        if day.get("turnover_diff_yi") is None and current is not None and previous is not None:
            day["turnover_diff_yi"] = round(current - previous, 1)
        previous = current
        result.append(day)
    return result


def previous_pool(db: DuckDBClient, target: str, previous: str | None) -> list[Row]:
    if not previous:
        return []
    return db.fetchall_dicts(
        """SELECT s.symbol, s.name, p.limit_times AS pre_limit_times, s.pct_chg AS pct_chg_pub,
                  CASE WHEN s.open>0 AND s.prev_close>0 THEN 100 * (s.open/s.prev_close - 1) END AS auc_pct_chg,
                  n.is_break
           FROM limit_pool_history p
           JOIN screener_daily_snapshot s ON s.symbol = p.symbol AND s.trade_date = ?
           LEFT JOIN limit_pool_history n ON n.symbol = p.symbol AND n.trade_date = ? AND n.limit_type='u'
           WHERE p.trade_date = ? AND p.limit_type='u' AND NOT p.is_break
                 AND upper(s.name) NOT LIKE '%ST%' AND s.name NOT LIKE '%退%' AND s.close>0 AND s.prev_close>0
           ORDER BY p.limit_times DESC, s.symbol""", [target, target, previous],
    )


def premium_stats(feedback: list[Row]) -> Row:
    def average(items: list[float]) -> float | None:
        return round(fmean(items), 2) if items else None
    close = [n for r in feedback if (n := observed(r.get("pct_chg_pub"))) is not None]
    opens = [n for r in feedback if (n := observed(r.get("auc_pct_chg"))) is not None]
    high = [n for r in feedback if (count(r.get("pre_limit_times")) or 0) >= 2
            and (n := observed(r.get("pct_chg_pub"))) is not None]
    return {
        "yes_zt_avg_pct": average(close), "yes_zt_open_pct": average(opens),
        "yes_zt_red_rate": percent(sum(n > 0 for n in close), len(close)),
        "yes_high_avg_pct": average(high), "yes_sample_count": len(close), "yes_high_count": len(high),
    }


def classify_days(days: list[Row], target: str, feedback: list[Row], *, local: bool) -> Row:
    bars: list[Row] = []
    prev: Row = {}
    header: Row = {}
    for day in days:
        iso = day["iso"]
        if iso > target:
            continue
        up, down = day["up_count"], day["down_count"]
        red = percent(up, up + down) if up is not None and down is not None else None
        temp, key, label, idx, tag = reading(day, prev)
        prev = {
            **{k: day[k] for k in ("iso", "zt_count", "dt_count", "up_count", "down_count", "turnover_yi", "max_board")},
            "mmdd": iso[5:], "temp": temp, "stage_key": key, "stage_label": label,
            "break_rate": day["break_rate_pct"], "deep_retrace": day["big_noodle_count"],
        }
        bars.append(prev)
        if iso == target:
            sampled = (up or 0) + (down or 0) + (day["flat_count"] or 0)
            gaps = [name for k, name in (("break_rate_pct", "炸板率"), ("big_noodle_count", "冲高回落"),
                                         ("max_board", "连板高度"), ("l2_up_rate", "连板晋级率")) if day[k] is None]
            notes = [f"涨跌统计覆盖 {sampled} 家" if sampled else "缺少当日涨跌样本"]
            if local and sampled and not day.get("market_breadth"):
                notes.append("剔除风险警示及退市股")
            if day.get("published"):
                notes.append("情绪采用当日归档值")
            elif temp is not None:
                notes.append("情绪按可用样本计算")
            if gaps:
                notes.append("、".join(gaps) + "缺记录")
            metrics = {k: v for k, v in day.items() if not k.startswith("_") and (local or k != "published")}
            header = dict(
                stage_key=key, stage_label=label, stage_idx=idx, inflection_tag=tag, temperature=temp,
                pulse_metrics={**metrics, **premium_stats(feedback), "red_ratio_pct": red,
                               "feel_tag": "涨多跌少" if red is not None and red > 50 else
                                           "跌多涨少" if red is not None and red < 50 else
                                           "涨跌持平" if red is not None else "样本不足",
                               "coverage_note": " · ".join(notes)},
            )
    if not header:
        empty = connected_day(target, {})
        header = classify_days([empty], target, [], local=local)
    header["cycle_15d"] = bars[-15:]
    return header


def high_feedback(feedback: list[Row], sealed_syms: set[str]) -> list[Row]:
    yes_high_raw = [r for r in feedback if (count(r.get("pre_limit_times")) or 0) >= 2
                    and observed(r.get("auc_pct_chg")) is not None and observed(r.get("pct_chg_pub")) is not None]
    yes_high_raw.sort(key=lambda r: (-int(float(r["pre_limit_times"])), -float(r["pct_chg_pub"])))
    yesterday_high_feedback: list[dict[str, Any]] = []
    for r in yes_high_raw[:10]:
        sym = normalize_symbol(str(r.get("symbol") or ""))
        pre_b = int(safe_float(r.get("pre_limit_times"), 2))
        auc_p = round(safe_float(r.get("auc_pct_chg"), 0.0), 2)
        cls_p = round(safe_float(r.get("pct_chg_pub"), 0.0), 2)
        is_brk = bool(r.get("is_break"))
        promoted = sym in sealed_syms
        hot_rank_val = r.get("hot_ths_normal_rank")
        hot_rank = int(hot_rank_val) if hot_rank_val is not None and str(hot_rank_val).isdigit() else None

        if promoted and auc_p >= 9.0:
            ftag, ftone = "高开晋级", "up"
        elif promoted and auc_p <= 1.5:
            ftag, ftone = "弱转强晋级", "up"
        elif promoted:
            ftag, ftone = "换手晋级", "up"
        elif is_brk:
            ftag, ftone = "盘中开板", "down"
        elif cls_p <= -4.0:
            ftag, ftone = "断板下跌", "down"
        elif cls_p >= 0:
            ftag, ftone = "收盘未跌", "gold"
        else:
            ftag, ftone = "收盘下跌", "optic"

        yesterday_high_feedback.append(
            {
                "symbol": sym,
                "code": sym.split(".")[0],
                "name": str(r.get("name") or sym),
                "pre_boards": pre_b,
                "auc_pct": auc_p,
                "close_pct": cls_p,
                "is_break": is_brk,
                "promoted": promoted,
                "hot_rank": hot_rank,
                "feedback_tag": ftag,
                "feedback_tone": ftone,
            }
        )

    return yesterday_high_feedback
