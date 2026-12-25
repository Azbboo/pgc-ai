"""Forward observation of sealed strategy signals, distinct from replay and portfolio P&L."""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import UTC, date, datetime, time
from functools import lru_cache
from math import isfinite, prod
from typing import Any
from zoneinfo import ZoneInfo

from app.domains.market import sessions
from app.domains.strategy.version_params import comparable, version_params
from app.engines.strategy_arena import (
    AUCTION_STRATEGY_IDS,
    EMOTION_LABEL_MAP,
    LIVE_STRATEGY_IDS,
    STRATEGY_BY_ID,
    derive_emotion_stage_from_pulse,
    evaluate_strategy_on_date,
    get_strategy_track,
)
from app.engines.strategy_arena.observed import market_break_rate
from app.engines.strategy_arena.outcomes import locked_entry, resolve_canonical_entry_price
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float

Row = dict[str, Any]
RULESET = "forward-1"
CN = ZoneInfo("Asia/Shanghai")
WINDOW = 60
LIMIT = 12
COMPARISON = "_comparison"


# Original forward-1 releases predate role fields. Never derive their core from today's catalog.
_LEGACY_CORE = frozenset({
    "vol_breakout", "first_board", "r08_weak_to_strong", "trend_core_dip_v2", "consumer_dividend_rotation",
})


def published_spec(spec: Row, version: Row | None) -> Row:
    if version is None:
        return spec
    retired = bool(version.get("is_retired", False))
    observer = retired or bool(version.get("is_observation_demoted", spec["strategy_id"] not in _LEGACY_CORE))
    warning = version.get("observation_warning", spec.get("observation_warning", "")) if observer else ""
    return dict(spec, is_retired=retired, is_observation_demoted=observer, observation_warning=warning)


def _picks(raw: str | Row | None) -> Row | None:
    if raw is None:
        return None
    values = json.loads(raw) if isinstance(raw, str) else dict(raw)
    values.pop(COMPARISON, None)
    return values


def effective_stage(bundle: Any, day: str) -> tuple[str, int | None]:
    index = bundle.date_to_idx.get(day, 0)
    previous = bundle.pulse_by_date.get(bundle.dates[index - 1]) if index else None
    key, temp = derive_emotion_stage_from_pulse(bundle.pulse_by_date.get(day), previous)
    record = bundle.emotion_by_date.get(day, {})
    if record.get("emotion_stage") in EMOTION_LABEL_MAP:
        return record["emotion_stage"], int(record["emotion_score"]) if record.get("emotion_score") is not None else temp
    return key, temp


def decision_stage(bundle: Any, day: str, sid: str, current: str, params: Row | None = None) -> str:
    """Only the previous session's reading is available at the uncrossing print."""
    if sid not in AUCTION_STRATEGY_IDS and (params or {}).get("entry_mode") != "AUCTION_OPEN":
        return current
    idx = bundle.date_to_idx.get(day, 0)
    if idx < 1:
        return "unknown"
    stage, temp = effective_stage(bundle, bundle.dates[idx - 1])
    return stage if temp is not None else "unknown"


def protected(sid: str, stage: str, params: Row) -> bool:
    blocked = set(params.get("blocked_stages") or [])
    if get_strategy_track(sid) == "TREND_ROTATION":
        return stage in (blocked - {"ebb", "ice"})
    return stage == "ebb" or stage in blocked


def protection(sid: str, stage: str, params: Row, rate: float | None) -> str:
    if stage not in EMOTION_LABEL_MAP:
        return "市场阶段待核"
    if protected(sid, stage, params):
        return "当前阶段暂停"
    if sid == "first_board":
        threshold = safe_float(params.get("max_market_break_rate"), 100.0)
        if rate is None and threshold < 100:
            return "全市场炸板率待核"
        if rate is not None and rate >= threshold:
            return f"全市场炸板率 {rate:g}% 已达 {threshold:g}% 上限"
    return ""


def observations(db: DuckDBClient, day: str) -> list[Row]:
    if not day or not db.fetch_scalar(
        "SELECT count(*) FROM information_schema.tables WHERE table_name='strategy_close_archive'"
    ):
        return []
    rows = db.fetchall_dicts(
        """SELECT trade_date,payload,published_at,CASE WHEN trade_date=? THEN picks END AS picks
           FROM strategy_close_archive
           WHERE trade_date<=? AND ruleset=? AND published_at<=?
           ORDER BY trade_date DESC LIMIT ?""",
        [day, day, RULESET, sessions.now_cn().astimezone(UTC).replace(tzinfo=None), WINDOW],
    )
    return [
        {
            "day": str(row["trade_date"]),
            "picks": _picks(row["picks"]),
            "published_at": row["published_at"].replace(tzinfo=UTC).astimezone(CN).isoformat(),
            **(json.loads(row["payload"]) if isinstance(row["payload"], str) else row["payload"]),
        }
        for row in reversed(rows)
        if eligible_release(row["trade_date"], row["published_at"])
    ]


def eligible_release(day, at: datetime) -> bool:
    # An archive can only describe the close verified on that same exchange day.
    local = (at if at.tzinfo else at.replace(tzinfo=UTC)).astimezone(CN)
    return local.date() == day and local.time() >= time(15, 5) and sessions.session_day(day)


def _score(events: list[Row]) -> Row:
    returns = [e["result"] for e in events]
    n = len(events)
    sessions = len({e["day"] for e in events})
    return {
        "samples": n,
        "sessions": sessions,
        "mean_pct": round(sum(returns) / n, 3) if n else None,
        "positive_pct": round(sum(y > 0 for y in returns) * 100 / n, 1) if n else None,
        "worst_pct": round(min(returns), 3) if n else None,
    }


def guard(stats: Row) -> Row:
    """Provisional display policy, never mutates strategy parameters or historical ranks."""
    n, days = stats["samples"], stats["sessions"]
    avg, positive = stats["mean_pct"], stats["positive_pct"]
    if n < 20 or days < 5:
        return {"level": "pending", "weight": 1.0, "reason": "待积累 5 个信号日、20 个样本"}
    if n >= 40 and days >= 10 and avg <= -2 and positive < 35:
        return {"level": "pause", "weight": 0.5, "reason": "持续走弱，暂停进入核心跟踪"}
    if avg < 0 and positive < 45:
        return {"level": "reduce", "weight": 0.75, "reason": "跟踪偏弱，排序分降至七五折"}
    return {"level": "normal", "weight": 1.0, "reason": "按原评分排序"}


@lru_cache(maxsize=2048)
def _next(before: str) -> str | None:
    day = date.fromisoformat(before)
    if sessions.session_day(day) and (following := sessions.domestic_day(day)):
        return following.isoformat()
    return None


def _horizon(sid: str, version: Row) -> int:
    if version_params(version).get("entry_mode") == "NEXT_OPEN":
        return 2
    return 10 if get_strategy_track(sid) == "TREND_ROTATION" else 1


def _outcome(record: Row, following: list[Row], symbol: str, delayed: bool = False) -> float | None:
    previous = record["day"]
    changes = []
    for later in following:
        # The overnight gap into the first tradable session is never earned.
        source = "opening_changes" if delayed and not changes else "changes"
        factor = later.get(source, {}).get(symbol)
        if _next(previous) != later["day"] or type(factor) not in (int, float) or not isfinite(factor) or factor <= 0:
            return None
        previous = later["day"]
        changes.append(factor)
    ratio = prod(changes)
    return round((ratio - 1) * 100, 5) if ratio > 0 and isfinite(ratio*100) else None


def report(history: list[Row], sid: str, version_id: str, *, as_of: str | None = None) -> Row:
    if as_of:
        history = [row for row in history if row["day"] <= as_of]
    horizon = 10 if get_strategy_track(sid) == "TREND_ROTATION" else 1
    pending = missing = 0
    complete: list[Row] = []
    stages: dict[str, list[Row]] = defaultdict(list)
    last: list[Row] = []
    for i, session in enumerate(history):
        version = session["versions"].get(sid)
        if not version or version["version_id"] != version_id:
            continue
        horizon = _horizon(sid, version)
        saved = version["guard"]
        if not last or last[-1]["level"] != saved["level"]:
            last.append({"day": session["day"], **saved})
        future = history[i + 1 : i + 1 + horizon]
        # Check the whole observed prefix, including signals that have not matured.
        # A past suspension or a missing archive is already a gap, never a future settlement.
        through = future[-1]["day"] if future else session["day"]
        following = _next(through) if len(future) < horizon else None
        overdue = as_of and following and following <= as_of
        for symbol in dict.fromkeys(session["signals"].get(sid, [])):
            outcome = _outcome(session, future, symbol, horizon == 2)
            if outcome is None or overdue or (len(future) < horizon and not following):
                missing += 1
                continue
            if len(future) < horizon:
                pending += 1
                continue
            event = {"day": session["day"], "symbol": symbol, "result": outcome, "until": future[-1]["day"]}
            complete.append(event)
            stages[session["stage"]].append(event)
    stats = _score(complete)
    return {
        **stats, "horizon": horizon, "waiting": pending, "missing": missing,
        "through": history[-1]["day"] if history else None,
        "from": history[0]["day"] if history else None,
        "guard": guard(stats), "changes": last[::-1],
        "stages": [{"label": EMOTION_LABEL_MAP.get(k, "未分类"), **_score(v)} for k, v in stages.items()],
        "recent": complete[-12:][::-1],
    }


def capture_strategies(db: DuckDBClient, at: datetime, verified: set[str]) -> bool:
    """Worker only. Capture at most once per verified close. Do not call from replay or API."""
    from app.domains.strategy.opportunities import verdicts_for
    from app.domains.strategy.repository import list_strategy_versions, load_market_history_bundle

    if db.read_only or not verified or not at.tzinfo:
        return False
    at = at.astimezone(CN)
    day = at.date().isoformat()
    if not sessions.session_day(at.date()) or at.time() < time(15, 5):
        return False
    if db.fetch_scalar("SELECT count(*) FROM strategy_close_archive WHERE trade_date=?", [day]):
        return False
    versions = {v["strategy_id"]: v for v in list_strategy_versions(db, "ACTIVE") if v["strategy_id"] in LIVE_STRATEGY_IDS}
    if not versions:
        return False
    records = db.fetchall_tuples(
        """SELECT upper(symbol),close,prev_close,name FROM screener_daily_snapshot
           WHERE trade_date=? AND close>0 AND vol>0 AND isfinite(vol) AND isfinite(close)""", [day],
    )
    if not records or not all(row[0] in verified for row in records):
        return False
    changes = {s: close / base for s, close, base, _ in records
               if base and base > 0 and isfinite(base) and isfinite(close / base) and close / base > 0}
    if not changes:
        return False
    bundle = load_market_history_bundle(db, initialize=False, use_cache=False, eval_days=1)
    if not bundle.dates or bundle.dates[-1] != day:
        return False
    stage, temp = effective_stage(bundle, day)
    known_stage = stage in EMOTION_LABEL_MAP and temp is not None
    rate = market_break_rate(bundle, day)
    shadows = list_strategy_versions(db, "SHADOW")
    data: Row = {
        "stage": stage if known_stage else "unknown", "temp": temp if known_stage else None,
        "market_break_rate": rate, "versions": {}, "signals": {}, "shadows": {}, "picks": {},
    }
    from app.domains.strategy.score_inputs import with_history
    from app.engines.strategy_arena.registry import ranked_scan

    history = observations(db, day)
    comparison = with_history(db, bundle, day, versions).score_history
    scans = ranked_scan(bundle, day, versions, comparison, evaluate=evaluate_strategy_on_date, display=True)
    for sid, v in versions.items():
        params = v["params"] or STRATEGY_BY_ID[sid]["default_params"]
        raw = scans[sid]
        # A stock can have a different score and track in each strategy. Group by strategy before
        # checking the gate, or a symbol-keyed verdict could leak across these independent scores.
        rows = [p for p in raw if p["symbol"] in changes]
        data["picks"][sid] = verdicts_for(db, rows, day, None, dated=True) if rows else []
        reason = protection(sid, decision_stage(bundle, day, sid, data["stage"], params), params, rate)
        tracked = [] if reason else raw[:LIMIT]
        data["signals"][sid] = list(dict.fromkeys(p["symbol"] for p in tracked if p["symbol"] in changes and not p.get("insufficient_history")))
        data["versions"][sid] = {
            "version_id": v["version_id"], "version_tag": v["version_tag"], "params": params,
            "name": STRATEGY_BY_ID[sid]["name"],
            "is_observation_demoted": STRATEGY_BY_ID[sid]["is_observation_demoted"],
            "is_retired": STRATEGY_BY_ID[sid]["is_retired"],
            "observation_warning": STRATEGY_BY_ID[sid].get("observation_warning", ""),
            "horizon": _horizon(sid, v),
            "stage_blocked": bool(reason), "protection": reason,
            "guard": report(history, sid, v["version_id"])["guard"],
        }
    for v in shadows:
        sid, vid = v["strategy_id"], v["version_id"]
        if sid not in versions or v["parent_version_id"] != versions[sid]["version_id"]:
            continue
        params = v["params"] or STRATEGY_BY_ID[sid]["default_params"]
        reason = protection(sid, decision_stage(bundle, day, sid, data["stage"], params), params, rate)
        tracked = []
        if not reason:
            tracked = ranked_scan(bundle, day, {sid: v}, dict(comparison), evaluate=evaluate_strategy_on_date)[sid][:LIMIT]
        data["shadows"][vid] = sid
        data["signals"][vid] = list(dict.fromkeys(p["symbol"] for p in tracked if p["symbol"] in changes and not p.get("insufficient_history")))
    needed = {sym for row in history[-10:] for stocks in row["signals"].values() for sym in stocks}
    data["changes"] = {s: changes[s] for s in needed if s in changes}
    data["opening_changes"] = {}
    for sym in needed.intersection(changes):
        bar = bundle.bars_by_sym.get(sym, {}).get(day, {})
        close = safe_float(bar.get("close"))
        price = resolve_canonical_entry_price(bundle, sym, day, 0, entry_mode="AUCTION_OPEN")
        if price > 0 and close > 0 and not locked_entry(bundle, sym, day, True):
            data["opening_changes"][sym] = close / price
    # Keep market-wide denominators outside the small rolling payload. Old archives lacking
    # this index can still settle their own selections but cannot establish missed coverage.
    data["picks"][COMPARISON] = {s: [name or "", changes[s]] for s, _, _, name in records if s in changes}
    picks = json.dumps(data.pop("picks"), ensure_ascii=False, allow_nan=False)
    db.execute(
        """INSERT INTO strategy_close_archive (trade_date,ruleset,payload,published_at,picks)
           VALUES (?,?,?,?,?) ON CONFLICT(trade_date) DO NOTHING""",
        [day, RULESET, json.dumps(data, ensure_ascii=False, allow_nan=False), at.astimezone(UTC).replace(tzinfo=None), picks],
    )
    return True


def shadow_verdict(history: list[Row], version: Row, current: Row | None = None) -> Row:
    """Only compare signals captured against the exact active parent on shared sessions."""
    vid, sid = version["version_id"], version["strategy_id"]
    horizon = _horizon(sid, version)
    if current is not None and not comparable(version, current):
        history = []
    paired: list[tuple[str, float, float]] = []
    samples = 0
    for i, session in enumerate(history):
        if session.get("shadows", {}).get(vid) != sid:
            continue
        if not comparable(version, session.get("versions", {}).get(sid, {})):
            continue
        future = history[i + 1 : i + 1 + horizon]
        if len(future) < horizon:
            break
        shadow, base = (
            [r for sym in session["signals"].get(key, []) if (r := _outcome(session, future, sym, horizon == 2)) is not None]
            for key in (vid, sid)
        )
        if shadow and base:
            paired.append((session["day"], sum(shadow) / len(shadow), sum(base) / len(base)))
            samples += len(shadow)
    days = len(paired)
    excess = round(sum(s - b for _, s, b in paired) / days, 3) if days else None
    if days < 5 or samples < 20 or excess is None:
        verdict, label = "COLLECTING", f"收盘留档 {days}/5 个可比日 · {samples}/20 笔"
    elif excess >= 0.2 and min(s - b for _, s, b in paired) >= -3:
        verdict, label = "READY_TO_PROMOTE", "留档表现领先，可提交转正"
    elif excess <= -0.3:
        verdict, label = "RECOMMEND_RETIRE", "留档表现落后，建议停用"
    else:
        verdict, label = "HOLD_OBSERVE", "留档表现尚无明显优势"
    return {
        "started_at": str(version.get("created_at") or "")[:10], "forward_days": days, "forward_picks": samples,
        "target_days": 5, "verdict": verdict, "verdict_label": label, "horizon": horizon,
        "excess_avg_close_pct": excess, "basis": "sealed",
        "shadow_avg_close_pct": round(sum(s for _, s, _ in paired) / days, 3) if days else None,
        "shadow_win_rate": round(sum(s > 0 for _, s, _ in paired) * 100 / days, 1) if days else None,
    }
