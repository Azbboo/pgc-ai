"""Describe the decision as of a particular close, with links to its evidence."""
from __future__ import annotations

import hashlib
import json
from datetime import date
from typing import Any, Literal

from fastapi import HTTPException

from app.domains.market.sessions import prior_session
from app.domains.sector.archive import close_facts, rank_history, read_closes, role_changes
from app.domains.sector.connections import overview
from app.domains.sector.inputs import _load_sector_inputs_from_db
from app.storage.duckdb_client import DuckDBClient

Level = Literal["CONCEPT", "INDUSTRY", "SUPER"]
Row = dict[str, Any]


def direction_summary(row: Row) -> Row:
    zt, red = row["zt_cnt"], row["red_ratio_pct"]
    enough = row["consecutive_days"] >= 21
    strong = row["rs_5d_pct"] > 0 and row["rs_20d_pct"] > 0 and row["above_ma20"]
    active = zt > 0 if row["has_limits"] else None
    conflict = None
    if active is not None and enough and active != strong:
        conflict = ("有涨停股，但中期趋势条件尚未同时满足。" if active
                    else "中期相对强度占优，当日没有封住涨停的成分股。")
    return {
        "short": (f"{zt} 家涨停" if active is not None else "涨停统计待补") + f" · 红盘 {red:.1f}%",
        "trend": (("站上" if row["above_ma20"] else "低于") + "20 日线 · " +
                  f"5 日超额 {row['rs_5d_pct']:+.2f} 点 · 20 日超额 {row['rs_20d_pct']:+.2f} 点")
                 if enough else "未连续覆盖 21 个交易日",
        "flow": f"近五日主力净额 {row['mf_net_5d_yi']:+.2f} 亿" if row["has_mf_5d"] else
                f"当日覆盖 {row['mf_covered']} / {row['member_count']} 家，五日净额待补",
        "conflict": conflict,
    }


def audit(db: DuckDBClient, level: Level, code: str, target: date) -> Row:
    td = target.isoformat()
    inp = _load_sector_inputs_from_db(db, days=50, end_trade_date=td)
    dates = inp["dates"]
    if not dates or dates[-1] != td:
        raise HTTPException(404, "该交易日没有可核对的板块记录")
    stored = read_closes(db, dates[-2] if len(dates) > 1 else td, td, level, only=code)
    ranked = rank_history(inp, level)

    def one(day: str) -> Row | None:
        if day in stored:
            return stored[day].get(code)
        return close_facts(db, inp, level, session=day, ranked=ranked, only=code).get(code)

    row = one(td)
    if not row:
        raise HTTPException(404, "当日没有这个板块的有效样本")
    previous = one(dates[-2]) if len(dates) > 1 and prior_session(td) == dates[-2] else None
    if previous and row["decision"]["version"] != previous["decision"]["version"]:
        previous = None
    snapshot = {k: v for k, v in row.items() if k not in ("members", "observed", "trend_observed", "close_idx")}
    snapshot.update(
        summary=direction_summary(row), changes=role_changes(row, previous),
        trend_count=len(row.get("trend_observed", [])),
        trend_changes=role_changes(row, previous, trend=True),
        trend_comparable=len(set(row.get("trend_observed", [])) & set((previous or {}).get("trend_observed", []))),
        prior_day=previous["trade_date"] if previous else None,
        prior_phase=previous["phase"] if previous else None,
        **overview(db, row, inp, target),
    )
    # Hash only reproducible, versioned evidence, not the time of a new read.
    raw = json.dumps(snapshot, ensure_ascii=False, sort_keys=True, allow_nan=False)
    snapshot["digest"] = hashlib.sha256(raw.encode()).hexdigest()
    return snapshot
