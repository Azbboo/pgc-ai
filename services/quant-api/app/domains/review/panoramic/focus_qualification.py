"""Point-in-time observations and independent qualifications, before display limits."""

import json
import re
from collections import defaultdict
from datetime import datetime
from math import isfinite
from statistics import fmean

from app.domains.cross_market.flow_guard import sanitize_main_net_yi
from app.domains.market.sessions import recent_sessions
from app.domains.market.tradability import TRADABLE_SQL
from app.engines.anomaly_space_engine import calc_limit_up, detect_board_spec
from app.engines.anomaly_urgency import anomaly_urgency
from app.engines.strategy_arena.board_scale import board_scale_for_symbol

INDEXES = ("000001.SH", "399006.SZ")
TREND = "trend_core_dip_v2"
FRONT = {"点火先锋", "空间高度", "容量中军", "助攻前排", "20cm弹性"}
STAGES = {"ferment", "diverge", "start", "ice", "ebb", "climax"}


def number(x):
    return x if type(x) in (int, float) and isfinite(x) else None


def cutoff(day):
    return datetime.fromisoformat(str(day)[:10] + "T09:30:00")


def regime(prices):
    signs = []
    for code in INDEXES:
        series = prices.get(code, [])
        if len(series) != 25 or any(not number(p) or p <= 0 for p in series):
            return "UNKNOWN"
        ma, previous = fmean(series[-20:]), fmean(series[:-5])
        signs.append(
            "BULL" if series[-1] > ma >= previous else "BEAR" if series[-1] < ma < previous else "NEUTRAL"
        )
    return signs[0] if signs[0] == signs[1] else "NEUTRAL"


def index_regime(db, day):
    days = recent_sessions(day, 25)
    prices = defaultdict(dict)
    for row in db.fetchall_dicts(
        """SELECT symbol,trade_date,close FROM index_benchmark_daily
           WHERE trade_date BETWEEN ? AND ? AND symbol IN (?,?)""",
        [days[0], day, *INDEXES],
    ):
        prices[row["symbol"]][str(row["trade_date"])[:10]] = row["close"]
    return regime({s: [series.get(d) for d in days] for s, series in prices.items()})


def quota_policy(stage, index, has_quotes=True):
    weak = stage in {"ice", "ebb"} or index not in {"BULL", "NEUTRAL"}
    if not has_quotes or stage not in STAGES:
        caps = (0, 0, 0)
    elif weak:
        caps = (2, 3, 0)
    else:
        caps = (2, 3, 1) if stage == "climax" else (4, 4, 2)
    note = (
        "行情或情绪资料不足，暂不筛选。"
        if not sum(caps)
        else f"观察上限为合力核心 {caps[0]} 只、趋势低吸 {caps[1]} 只、竞价弱转强 {caps[2]} 只。"
    )
    return dict(
        zip("ABC", caps, strict=True),
        stage_key=stage,
        index_regime=index,
        ban_1b_resonance_today=weak,
        note=note,
    )


def observed_market(db, day):
    return {
        r["symbol"]: r
        for r in db.fetchall_dicts(
            f"""
        SELECT q.symbol,q.name,q.close,q.prev_close,q.pct_chg,q.high,q.low,q.vol,q.amount_yi,
               ({TRADABLE_SQL} AND isfinite(q.amount_yi) AND q.amount_yi>0
               AND isfinite(q.pct_chg) AND q.high>=q.close AND q.close>=q.low AND q.low>0) AS tradable,
               v.turnover_rate,f.main_net_yi,f.source_flags
        FROM screener_daily_snapshot q
        LEFT JOIN daily_valuation v USING (trade_date,symbol)
        LEFT JOIN stock_capital_flow_daily f USING (trade_date,symbol)
        WHERE q.trade_date=? ORDER BY q.symbol""",
            [day],
        )
    }


def window(rows, days, name, symbol):
    """Rebase backwards using each session's own reference. Do not bridge gaps."""
    bars = []
    latest = rows.get(days[-1], {}).get("close")
    price = latest
    result = {}
    active = True
    for d in reversed(days):
        row = rows.get(d, {})
        close, prev = number(row.get("close")), number(row.get("prev_close"))
        if not close or not prev or min(close, prev) <= 0 or not price or not isfinite(price):
            break
        active = active and bool(row.get("active"))
        bars.append(price)
        price *= prev / close
        if price <= 0 or not isfinite(price):
            break
        n = len(bars)
        if n == 5 and active:
            result.update(ma5=fmean(bars), ret_5d=round((latest / price - 1) * 100, 10))
        if n == 10:
            gain = (latest / price - 1) * 100
            spec = detect_board_spec(symbol, name)
            urgency = anomaly_urgency(
                spec,
                [dict(close=b, bench_pct=0) for b in reversed(bars)],
                "SIMPLE",
                0,
                room_pct=spec.severe_10d_pct - gain,
            )
            if urgency["urgency_level"] == "CRITICAL_SEVERE":
                result["danger"] = f"近10日累计上涨 {gain:.1f}%，接近或触及严重异动红线。"
        if n == 20 and active:
            result["ma20"] = fmean(bars)
        if n == 25 and active:
            result["ma20_5d_ago"] = fmean(bars[5:])
    result["closes"] = bars
    return result


def add_windows(db, day, facts):
    if not facts:
        return
    days = recent_sessions(day, 25)
    series = defaultdict(dict)
    for r in db.fetchall_dicts(
        """SELECT q.symbol,q.trade_date,q.close,q.prev_close,
          (q.vol>0 AND isfinite(q.vol) AND NOT coalesce(f.is_suspended,false)) AS active
          FROM screener_daily_snapshot q LEFT JOIN stock_fundamental_risk f
          ON q.trade_date=f.as_of_date AND q.symbol=f.symbol
          WHERE q.trade_date BETWEEN ? AND ? AND q.symbol IN (SELECT unnest(?::VARCHAR[]))""",
        [days[0], day, sorted(facts)],
    ):
        series[r["symbol"]][str(r["trade_date"])[:10]] = r
    for sym, f in facts.items():
        f.update(window(series[sym], days, f.get("name") or "", sym))
        flow = sanitize_main_net_yi(f.get("main_net_yi"), f.get("amount_yi"))
        f["main_net_yi"] = flow if "kp" in (f.get("source_flags") or "").split(",") else None
        f["turnover_rate"] = number(f.get("turnover_rate")) or None


def trend_signals(db, day, versions):
    if not (version := versions.get(TREND)):
        return {}
    row = db.fetchone_dict(
        """SELECT payload FROM strategy_close_archive
        WHERE trade_date=? AND ruleset='forward-1' AND published_at<=?""",
        [day, cutoff(day)],
    )
    if not row:
        return {}
    try:
        data = json.loads(row["payload"]) if isinstance(row["payload"], str) else row["payload"]
        record = data["versions"][TREND]
        signals = data["signals"][TREND]
        if (
            record["version_id"] != version
            or record["stage_blocked"] is not False
            or not isinstance(signals, list)
        ):
            return {}
    except (KeyError, ValueError, TypeError):
        return {}
    if not all(isinstance(s, str) for s in signals) or len(set(signals)) != len(signals):
        return {}
    return {
        r["symbol"]: r
        for r in db.fetchall_dicts(
            """SELECT symbol,score,grade,version_id FROM strategy_daily_picks
             WHERE trade_date=? AND strategy_id=? AND version_id=?""",
            [day, TREND, version],
        )
        if r["symbol"] in signals and valid_grade(r)
    }


def valid_grade(row):
    return row.get("grade") in ("S", "A") and (number(row.get("score")) or 0) >= 70


def distribution_excluded(f):
    turnover, net, amount = (number(f.get(k)) for k in ("turnover_rate", "main_net_yi", "amount_yi"))
    return bool(
        (turnover and 0 < turnover < 25)
        or (net is not None and net >= 0)
        or (net is not None and amount and amount > 0 and abs(net) / amount < 0.03)
    )


_DEFENSIVE = re.compile(
    "银行|城商行|农商行|保险|人寿|石油石化|石化|石油加工|石油贸易|石油开采|油气开采|油服工程|油气服务|"
    "炼油|白酒|煤炭|煤矿|焦炭|火力发电|水力发电|水电|火电|新型电力|供气供热|"
    "燃气供应|水务|港口|航运|公路铁路|铁路运输|公路运输|"
    "电力供应|电力运营|公用事业|高速公路|高速运营|电信运营|通信运营|运营商|低波红利|红利低波|高股息|红利防守"
)
_DEFENSIVE_NAME = re.compile(
    "银行$|人寿$|保险$|茅台|中国石油|中国石化|中国海油|中国神华|中国移动|中国电信|中国联通|高速$|长江电力"
)


def defensive(f):
    for key in ("industry", "static_industry", "industry_name", "sector", "style", "style_tag", "style_tags"):
        label = str(f.get(key) or "").strip()
        if label in {
            "电力",
            "石油",
            "高速",
            "路桥",
            "公路",
            "铁路",
            "水运",
            "供热",
            "电力公用",
            "油服",
            "电信",
            "燃气",
            "公用",
            "供水",
            "饮料制造-白酒",
        } or _DEFENSIVE.search(label):
            return True
    return bool(_DEFENSIVE_NAME.search(f.get("name") or ""))


def qualifies_b1(f, stage):
    if defensive(f) or not f.get("tradable") or not f.get("mainline_tag"):
        return False
    close, ma, prior, pct, ret, turn, net, amount = (
        number(f.get(k))
        for k in (
            "close",
            "ma20",
            "ma20_5d_ago",
            "pct_chg",
            "ret_5d",
            "turnover_rate",
            "main_net_yi",
            "amount_yi",
        )
    )
    return (
        None not in (close, ma, prior, pct, ret, turn, net, amount)
        and close > ma >= prior > 0
        and 0 <= pct <= (11 if board_scale_for_symbol(f["symbol"]) == 2 else 7)
        and -2 <= ret < (10 if stage == "climax" else 18)
        and turn >= 2
        and amount > 0
        and net >= 0.5
        and net / amount >= 0.015
    )


def first_board(f, board, available):
    if board is not None:
        times = board.get("limit_times")
        if board.get("is_break") is False and type(times) is int and times > 0:
            return times == 1
        return None
    # An unrelated row in the limit pool does not establish this stock's status.
    previous, close = number(f.get("prev_close")), number(f.get("close"))
    if available and previous and previous > 0 and close and close > 0:
        spec = detect_board_spec(f["symbol"], f.get("name") or "")
        if close < calc_limit_up(previous, spec.limit_ratio):
            return False
    return None


def a_sources(f, policy):
    pct, close, ma, lasa, total = (
        number(f.get(k)) for k in ("pct_chg", "close", "ma5", "lasa_seat_count", "raw_total_wan")
    )
    first, resonance = f.get("is_sealed_1b"), f.get("resonance")
    if (
        None in (pct, close, ma, lasa, total)
        or type(first) is not bool
        or type(resonance) is not bool
        or not f.get("seats_verified")
        or f.get("locked")
        or not f.get("low")
        or not f.get("high")
        or (pct > 0 and f["high"] == f["low"])
        or pct <= -2
        or close < ma * 0.985
        or lasa >= 2
        or not distribution_excluded(f)
        or (first and resonance and (total < 15000 or policy["ban_1b_resonance_today"]))
    ):
        return []
    lanes = []
    daily = f.get("institutional_days", [])
    if (
        len(daily) == 3
        and all(number(v) is not None for v in daily)
        and sum(v > 0 for v in daily) >= 2
        and sum(daily) >= 3000
        and daily[0] > -1500
    ):
        lanes.append("A1")
    if resonance and f["inst_wan"] >= 1500 and f["hot_wan"] > 0:
        lanes.append("A2")
    if f.get("role") in FRONT and f.get("mainline_tag") and total >= 2000:
        lanes.append("A3")
    return lanes


def qualify(f, policy):
    if not f.get("tradable") or f.get("hard"):
        return []
    stage = policy["stage_key"]
    lanes = []
    if not f.get("soft"):
        if policy["A"]:
            lanes.extend(a_sources(f, policy))
        ret = number(f.get("ret_5d"))
        ma = number(f.get("ma20"))
        if (
            policy["B"]
            and not defensive(f)
            and (number(f.get("turnover_rate")) or 0) >= 2
            and ma
            and ma > 0
            and (stage != "climax" or (ret is not None and ret < 10))
        ):
            if qualifies_b1(f, stage):
                lanes.append("B1")
            if f.get("latent") and f["close"] >= ma * 0.97:
                lanes.append("B2")
            if (
                f.get("trend")
                and valid_grade(f["trend"])
                and f["close"] > ma
                and ret is not None
                and -2 <= ret < 18
            ):
                lanes.append("B3")
    if (
        policy["C"]
        and f.get("role") in FRONT
        and f.get("mainline_tag")
        and f.get("opened")
        and f["pct_chg"] >= 2
        and f["amount_yi"] >= 5
    ):
        lanes.append("C")
    return lanes
