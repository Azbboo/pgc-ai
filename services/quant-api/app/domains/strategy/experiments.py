"""Bounded user-defined end-of-day filters and date-capped forward observations."""

from __future__ import annotations

import hashlib
import json
from datetime import date
from typing import Any, Literal, Self

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domains.market.sessions import closed_through, now_cn, recent_sessions, session_day
from app.storage.duckdb_client import DuckDBClient

Metric = Literal["pct", "amount", "price", "volume_ratio", "turnover", "flow", "change5", "gap5", "gap20"]
Op = Literal["gte", "gt", "lte", "lt"]
OPS = {"gte": ">=", "lte": "<=", "gt": ">", "lt": "<"}
Row = dict[str, Any]
RULE = "close-observation-2"


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True, allow_inf_nan=False)


class Criterion(Input):
    field: Metric
    op: Op
    value: float = Field(ge=-100000, le=100000)


class Block(Input):
    clauses: list[Criterion] = Field(min_length=1, max_length=8)

    @model_validator(mode="after")
    def bounds(self) -> Self:
        for lo in self.clauses:
            if lo.op not in {"gt", "gte"}:
                continue
            for hi in self.clauses:
                if hi.field != lo.field or hi.op not in {"lt", "lte"}:
                    continue
                if lo.value > hi.value or (lo.value == hi.value and (lo.op == "gt" or hi.op == "lt")):
                    raise ValueError("同一组条件中存在冲突的上下限")
        return self


class Study(Input):
    start: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    end: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    groups: list[Block] = Field(min_length=1, max_length=4)
    rank: Metric = "amount"
    descending: bool = True
    daily_limit: int = Field(default=5, ge=1, le=20)
    horizon: Literal[1, 3, 5, 10, 20] = 1
    cost_bps: int = Field(default=0, ge=0, le=200)

    @model_validator(mode="after")
    def validate_days(self) -> Self:
        if not 0 <= (date.fromisoformat(self.end) - date.fromisoformat(self.start)).days <= 150:
            raise ValueError("日期范围应按先后排列，最多 150 个自然日")
        return self


def available_days(db: DuckDBClient) -> list[str]:
    through = closed_through(now_cn())
    rows = db.fetchall_tuples(
        """SELECT DISTINCT trade_date FROM screener_daily_snapshot WHERE trade_date<=?
           AND close>0 AND isfinite(close) AND isfinite(vol) AND vol>0 ORDER BY trade_date DESC""", [through],
    )
    return [str(d) for d, in rows if session_day(d)][:250]


def _predicate(study: Study) -> tuple[str, list[float]]:
    # Metric, sort and comparison operators are closed enums. All user values remain bound.
    blocks, values = [], []
    for block in study.groups:
        clauses = []
        for c in block.clauses:
            clauses.append(f'(CASE WHEN isfinite("{c.field}") THEN "{c.field}" {OPS[c.op]} ? END)')
            values.append(c.value)
        blocks.append("(" + " AND ".join(clauses) + ")")
    return "(" + " OR ".join(blocks) + ")", values


def _scan(db: DuckDBClient, spec: Study, calendar: list[str]) -> list[Row]:
    predicate, binds = _predicate(spec)
    direction = "DESC" if spec.descending else "ASC"
    # Window frames may not hop over a missing stock session. Outcome columns are
    # computed separately and never referenced by a condition, ordering, or coverage.
    return db.fetchall_dicts(
        f"""WITH calendar AS (
              SELECT unnest(?::DATE[]) AS trade_date, unnest(range(1, ?+1)) AS session_idx
            ), quotes AS (
              SELECT s.trade_date, c.session_idx, s.symbol, s.name, s.close AS price,
                     s.vol, CASE WHEN s.amount_yi>0 AND isfinite(s.amount_yi) THEN s.amount_yi END AS amount,
                     CASE WHEN s.prev_close>0 AND isfinite(s.prev_close) AND isfinite(s.close/s.prev_close) THEN s.close/s.prev_close END AS ratio,
                     CASE WHEN s.prev_close>0 AND isfinite(s.prev_close) AND isfinite(s.pct_chg) THEN s.pct_chg END AS pct,
                     CASE WHEN v.turnover_rate>=0 AND isfinite(v.turnover_rate) THEN v.turnover_rate END AS turnover,
                     CASE WHEN isfinite(f.main_net_yi) AND isfinite(s.amount_yi) AND s.amount_yi>0
                               AND abs(f.main_net_yi)<=s.amount_yi THEN f.main_net_yi END AS flow
              FROM screener_daily_snapshot s JOIN calendar c USING(trade_date)
              LEFT JOIN daily_valuation v ON s.symbol=v.symbol AND s.trade_date=v.trade_date
              LEFT JOIN stock_capital_flow_daily f ON s.symbol=f.symbol AND s.trade_date=f.trade_date
              WHERE s.close>0 AND isfinite(s.close) AND s.vol>0 AND isfinite(s.vol)
            ), observed AS (
              SELECT *,
                CASE WHEN session_idx-lag(session_idx,5) OVER w=5
                     THEN vol/NULLIF(avg(vol) OVER (w ROWS BETWEEN 5 PRECEDING AND 1 PRECEDING),0) END AS volume_ratio,
                CASE WHEN session_idx-min(session_idx) OVER p5=4 AND count(ratio) OVER p5=5
                     THEN (product(ratio) OVER p5 - 1)*100 END AS change5,
                CASE WHEN session_idx-min(session_idx) OVER p5=4
                     THEN (price/NULLIF(avg(price) OVER p5,0) - 1)*100 END AS gap5,
                CASE WHEN session_idx-min(session_idx) OVER p20=19
                     THEN (price/NULLIF(avg(price) OVER p20,0) - 1)*100 END AS gap20,
                CASE WHEN max(session_idx) OVER ahead-session_idx=? AND count(ratio) OVER ahead=?
                     THEN (product(ratio) OVER ahead - 1)*100 END AS outcome,
                count(ratio) OVER ahead AS observed_days, max(trade_date) OVER ahead AS until_day
              FROM quotes
              WINDOW w AS (PARTITION BY symbol ORDER BY session_idx),
                     p5 AS (w ROWS BETWEEN 4 PRECEDING AND CURRENT ROW),
                     p20 AS (w ROWS BETWEEN 19 PRECEDING AND CURRENT ROW),
                     ahead AS (w ROWS BETWEEN 1 FOLLOWING AND {spec.horizon} FOLLOWING)
            ), checks AS (
                SELECT *, {predicate} AS meets FROM observed WHERE trade_date>=?
            ), ranked AS (
                SELECT *, count(*) OVER d AS scanned, count(meets) OVER d AS covered,
                       count(*) FILTER(WHERE meets) OVER d AS matched,
                       count(*) FILTER(WHERE meets AND isfinite("{spec.rank}")) OVER d AS sortable,
                       row_number() OVER(
                         PARTITION BY trade_date ORDER BY (meets IS TRUE AND isfinite("{spec.rank}")) DESC NULLS LAST,
                         "{spec.rank}" {direction} NULLS LAST, symbol
                       ) AS seq
                FROM checks WINDOW d AS (PARTITION BY trade_date)
            ) SELECT * FROM ranked WHERE seq=1 OR (seq<=? AND seq<=sortable)
              ORDER BY trade_date DESC,seq""",
        [calendar, len(calendar), spec.horizon, spec.horizon, *binds, spec.start, spec.daily_limit],
    )


def _stats(changes: list[float]) -> Row:
    n = len(changes)
    return {
        "samples": n, "average": round(sum(changes) / n, 4) if n else None,
        "positive": round(100 * sum(x > 0 for x in changes) / n, 1) if n else None,
        "worst": min(changes, default=None),
    }


def run(db: DuckDBClient, spec: Study) -> Row:
    from math import isfinite

    days = available_days(db)
    if spec.start not in days or spec.end not in days:
        raise HTTPException(422, "请选择已收盘且有行情的交易日")
    calendar = recent_sessions(spec.end, 80)
    if spec.start not in calendar[-60:]:
        raise HTTPException(422, "一次最多核验 60 个交易日，包括中间未收录的交易日")
    sessions = calendar[calendar.index(spec.start):][::-1]
    data = _scan(db, spec, calendar[max(0, calendar.index(spec.start)-20):])
    used = sorted({c.field for g in spec.groups for c in g.clauses} | {spec.rank})
    by_day: dict[str, Row] = {}
    changes: list[float] = []
    waiting = missing = 0
    for r in data:
        td = str(r["trade_date"])
        if td not in by_day:
            by_day[td] = {
                "day": td, "scanned": r["scanned"], "covered": r["covered"],
                "matched": r["matched"], "sortable": r["sortable"], "picks": [],
            }
        if r["seq"] > r["sortable"]:
            continue
        result = r["outcome"]
        left = sessions.index(td)
        if left < spec.horizon:
            if r["observed_days"] == left:
                status = "waiting"
                waiting += 1
            else:
                status = "missing"
                missing += 1
        elif result is None or not isfinite(result) or str(r["until_day"]) != sessions[left-spec.horizon]:
            status = "missing"
            missing += 1
        else:
            status = "settled"
            changes.append(round(result - spec.cost_bps / 100, 4))
        by_day[td]["picks"].append({
            "symbol": r["symbol"], "name": r["name"], "price": round(r["price"], 3),
            "values": {k: round(r[k], 4) if r[k] is not None and isfinite(r[k]) else None for k in used},
            "status": status, "change": changes[-1] if status == "settled" else None,
            "until": str(r["until_day"]) if status == "settled" else None,
        })
    for entry in by_day.values():
        entry["outcome"] = _stats([p["change"] for p in entry["picks"] if p["change"] is not None])
    result = {
        "rule": RULE, "study": spec.model_dump(),
        "summary": {**_stats(changes), "waiting": waiting, "missing": missing, "days": len(by_day)},
        "days": list(by_day.values()), "missing_days": [day for day in sessions if day not in by_day],
    }
    body = json.dumps(result, sort_keys=True, allow_nan=False, ensure_ascii=False, separators=(",", ":"))
    result["digest"] = hashlib.sha256(body.encode()).hexdigest()
    return result
