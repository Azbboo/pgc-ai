"""Bounded, dated reads for a task. Do not combine the market and transactional connections."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from math import prod

from fastapi import HTTPException

from app.domains.account.research_events import boundary, local_day, public_events
from app.domains.cross_market.flow_guard import CLEAN_MAIN_NET_SQL
from app.domains.market.pulse_fields import observed
from app.domains.market.sessions import recent_sessions, session_day
from app.domains.monitor.preferences import Row, stamp
from app.domains.research import library, memory_facade, methods
from app.domains.research.spec import Scope
from app.domains.strategy.experiments import Study, run
from app.storage.duckdb_client import DuckDBClient


def personal(db: DuckDBClient, owner: str, scope: Scope) -> Row:
    docs = []
    for ref in scope.materials:
        r = library.usable(db, owner, ref)
        if r["symbol"] and r["symbol"] not in scope.symbols:
            raise HTTPException(422, "资料对应的股票未在本次范围内")
        docs.append(
            {
                "title": r["title"],
                "recorded_at": r["recorded_at"],
                "source": r["source"],
                "digest": r["digest"],
                "symbol": r["symbol"],
                "key": ref.key,
                "revision": ref.revision,
                "excerpt": r["body"][:1200],
                "truncated": len(r["body"]) > 1200,
            }
        )
    selected = []
    if scope.memories:
        choices = {r["key"]: r for r in memory_facade.relevant(db, owner, scope.symbols)}
        for ref in scope.memories:
            r = choices.get(ref.key)
            if not r or r["revision"] != ref.revision:
                raise HTTPException(409, "记忆已停用或发生变化，请重新选择")
            selected.append(r)
    method = None
    if scope.method:
        method = methods.read(db, owner, scope.method, enabled=True)
        method.pop("result")
    if scope.to_day:
        cutoff = stamp(boundary(date.fromisoformat(scope.to_day)))
        if any(r["recorded_at"] > cutoff for r in [*docs, *selected, *([method] if method else [])]):
            raise HTTPException(422, "历史研究不能加入当时尚未留存的个人资料")
    return {"materials": docs, "memories": selected, "method": method}


def existing(db: DuckDBClient, owner: str, scope: Scope) -> Row | None:
    ref = scope.follow
    if not ref:
        return None
    previous = db.fetchone_dict(
        """SELECT payload FROM user_research_reports WHERE user_id=? AND job_id=? AND revision=?""",
        [owner, ref.key, ref.revision],
    )
    if not previous:
        raise library.missing()
    snapshot = json.loads(previous["payload"])["evidence"]
    if snapshot["symbols"] != scope.symbols:
        raise HTTPException(422, "追问范围与原报告不一致")
    if scope.basis == "frozen":
        if snapshot["memories"] or snapshot["materials"] or snapshot["method"]:
            raise HTTPException(422, "原报告包含个人资料，请改选最新资料并逐项授权")
        return snapshot
    return None


def has_close(db: DuckDBClient, symbols: list[str], day: date) -> bool:
    marks = ",".join("?" for _ in symbols)
    return bool(db.fetch_scalar(
        f"""SELECT count(*) FROM screener_daily_snapshot WHERE trade_date=? AND symbol IN ({marks})
             AND close>0 AND isfinite(close) AND vol>0 AND isfinite(vol)""", [day, *symbols],
    ))


def days(db: DuckDBClient, scope: Scope, now: datetime) -> list[str]:
    day = local_day(now)
    if now < boundary(day) + timedelta(minutes=5):
        day -= timedelta(days=1)
    if scope.to_day:
        day = min(day, date.fromisoformat(scope.to_day))
    records = [d for d, in db.fetchall_tuples(
        """SELECT DISTINCT trade_date FROM screener_daily_snapshot
             WHERE trade_date<=? AND close>0 AND isfinite(close) AND vol>0 AND isfinite(vol)
             ORDER BY trade_date DESC LIMIT 270""",
        [day],
    )]
    end = next((d for d in records if session_day(d)), None)
    if scope.to_day and (not end or str(end) != scope.to_day):
        raise HTTPException(422, "缺少选定截止日的有效收盘行情")
    if not end:
        return []
    count = 270 if scope.from_day else 20 if scope.level == "quick" else 60
    # Use the exchange calendar so a day with no rows cannot silently extend an average.
    window = recent_sessions(str(end), count)[::-1]
    if scope.from_day:
        if scope.from_day not in window or date.fromisoformat(scope.from_day) not in records:
            raise HTTPException(422, "缺少选区起点的有效收盘行情")
        window = window[: window.index(scope.from_day) + 1]
    return window


def _stock(symbol: str, quotes: dict[str, Row], window: list[str]) -> Row:
    recent = [quotes.get(day) for day in window]
    latest = recent[0]
    name = next((r["name"] for r in recent if r), None)
    result: Row = {
        "symbol": symbol,
        "name": name or symbol[:6],
        "sessions": len(window),
        "observed": len(quotes),
    }
    if not latest:
        return result
    result.update({k: observed(latest[k], positive=True) for k in ("close", "amount")})
    result["pct"] = observed(latest["pct"])
    for n in (5, 20):
        ratios = [r["ratio"] for r in recent[:n] if r and observed(r["ratio"], positive=True)]
        if len(ratios) == n:
            result[f"change{n}"] = observed((prod(ratios) - 1) * 100)
        values = [r["close"] for r in recent[:n] if r and observed(r["close"], positive=True)]
        if len(values) == n and sum(values) > 0:
            result[f"ma{n}"] = observed(sum(values) / n, positive=True)
    failures = [
        (r["pct"], str(r["trade_date"]))
        for r in recent[1:]
        if r and observed(r["pct"]) is not None and r["pct"] < 0
    ]
    result["worst"] = list(min(failures)) if failures else None
    return result


def _quotes(db: DuckDBClient, symbols: list[str], window: list[str]) -> list[Row]:
    args = ",".join("?" for _ in symbols)
    rows = db.fetchall_dicts(
        f"""SELECT s.trade_date,s.symbol,s.name,s.close,s.amount_yi AS amount,
                   CASE WHEN s.prev_close>0 AND isfinite(s.prev_close) THEN s.close/s.prev_close END AS ratio,
                   CASE WHEN s.prev_close>0 AND isfinite(s.prev_close) THEN s.pct_chg END AS pct
              FROM screener_daily_snapshot s
             WHERE s.trade_date BETWEEN ? AND ? AND s.symbol IN ({args})
               AND isfinite(s.close) AND s.close>0 AND s.vol>0 AND isfinite(s.vol) ORDER BY s.trade_date DESC""",
        [window[-1], window[0], *symbols],
    )
    data: dict[str, dict[str, Row]] = {s: {} for s in symbols}
    for row in rows:
        if str(row["trade_date"]) in window:
            data[row["symbol"]][str(row["trade_date"])] = row
    return [_stock(s, data[s], window) for s in symbols]


def _valuations(db: DuckDBClient, symbols: list[str], day: str) -> dict[str, Row]:
    args = ",".join("?" for _ in symbols)
    rows = db.fetchall_dicts(
        f"""SELECT symbol, volume_ratio, pe_ttm AS pe, pb FROM daily_valuation
             WHERE trade_date=? AND symbol IN ({args})""",
        [day, *symbols],
    )
    return {
        row["symbol"]: {k: observed(row[k], positive=True) for k in ("volume_ratio", "pe", "pb")}
        for row in rows
    }


def _flows(db: DuckDBClient, symbols: list[str], day: str) -> dict[str, float | None]:
    args = ",".join("?" for _ in symbols)
    rows = db.fetchall_dicts(
        f"""SELECT symbol, {CLEAN_MAIN_NET_SQL} AS flow,
                   regexp_matches(source_flags,'(^|,)(l2|kp)(,|$)') AS has_flow
              FROM stock_capital_flow_daily f LEFT JOIN screener_daily_snapshot s USING(trade_date,symbol) WHERE trade_date=? AND symbol IN ({args})""",
        [day, *symbols],
    )
    return {
        row["symbol"]: observed(row["flow"]) if row["flow"] or row["has_flow"] else None
        for row in rows
    }


def _market(db: DuckDBClient, day: str) -> Row:
    total, up, down, mean = db.fetchall_tuples(
        """SELECT COUNT(*),COUNT(*) FILTER (WHERE pct_chg>0),COUNT(*) FILTER (WHERE pct_chg<0),AVG(pct_chg)
           FROM screener_daily_snapshot WHERE trade_date=? AND close>0 AND vol>0 AND prev_close>0
             AND isfinite(close) AND isfinite(vol) AND isfinite(prev_close) AND isfinite(pct_chg)""",
        [day],
    )[0]
    return {"total": total, "up": up, "down": down, "mean": observed(mean)}


def _peers(db: DuckDBClient, symbols: list[str], day: str) -> list[Row]:
    args = ",".join("?" for _ in symbols)
    return db.fetchall_dicts(
        f"""SELECT m.symbol,min(m.sector_name) AS industry,count(*) AS samples,
                   round(avg(q.pct_chg),3) AS mean,arg_max(q.name, q.pct_chg ORDER BY q.symbol) AS leader,
                   max(q.pct_chg) AS gain
              FROM sector_member_map m JOIN sector_member_map p
                ON p.trade_date=m.trade_date AND p.level=m.level AND m.sector_code=p.sector_code
               AND p.symbol<>m.symbol
              JOIN screener_daily_snapshot q ON p.trade_date=q.trade_date AND p.symbol=q.symbol
             WHERE m.trade_date=? AND m.level='INDUSTRY' AND m.symbol IN ({args})
               AND q.close>0 AND q.prev_close>0 AND q.vol>0 AND isfinite(q.pct_chg) AND isfinite(q.close) AND isfinite(q.prev_close) AND isfinite(q.vol)
             GROUP BY m.symbol,m.sector_code HAVING count(*)>=2
             ORDER BY m.symbol,samples DESC,m.sector_code""",
        [day, *symbols],
    )


def gather(db: DuckDBClient, owner: str, scope: Scope, now: datetime) -> Row:
    prior = existing(db, owner, scope)
    if prior:
        return prior
    window = days(db, scope, now)
    day = window[0] if window else None
    until = min(now, boundary(date.fromisoformat(day))) if scope.to_day else now
    since = boundary(date.fromisoformat(scope.from_day), 0) if scope.from_day else until - timedelta(days=14)
    selected = personal(db, owner, scope)
    issues = []

    def attempt(role, read, default):
        try:
            return read()
        except Exception:
            issues.append(role)
            return default

    quotes = attempt("quant", lambda: _quotes(db, scope.symbols, window), []) if day else []
    # A missing auxiliary snapshot must not drop a verified close or a different role's evidence.
    if day and quotes:
        valuations = attempt("company", lambda: _valuations(db, scope.symbols, day), {})
        flows = attempt("capital", lambda: _flows(db, scope.symbols, day), {})
        for quote in quotes:
            if not quote.get("close"):
                continue
            symbol = quote["symbol"]
            quote.update(valuations.get(symbol, {}))
            flow, amount = flows.get(symbol), quote.get("amount")
            quote["flow"] = flow if flow is not None and amount and abs(flow) <= amount else None
    events = attempt("events", lambda: public_events(db, since, until, set(scope.symbols)), [])
    hits = []
    if selected["method"] and day:
        study = Study(**{**selected["method"]["study"], "start": day, "end": day})
        result = attempt("method", lambda: run(db, study)["days"], [])
        hits = [p["symbol"] for daily in result for p in daily["picks"] if p["symbol"] in scope.symbols]
    return {
        **selected,
        "symbols": scope.symbols,
        "day": day,
        "start": window[-1] if window else None,
        "until": stamp(until),
        "from_news": stamp(since),
        "quotes": quotes,
        "hits": hits,
        "market": attempt("market", lambda: _market(db, day), {}) if day else {},
        "peers": attempt("industry", lambda: _peers(db, scope.symbols, day), []) if day else [],
        "events": events[:30],
        "event_count": len(events),
        "issues": issues,
    }
