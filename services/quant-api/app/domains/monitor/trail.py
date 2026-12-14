"""Dated observations and the actions that actually refer to each preserved observation."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime

from app.domains.monitor.preferences import Row
from app.storage.duckdb_client import DuckDBClient

ACTIONS = {
    "read": "已读提醒",
    "later": "暂缓提醒",
    "resume": "恢复提醒",
    "useful": "标记有用",
    "noise": "标记干扰",
    "clear": "撤回评价",
}


@dataclass(frozen=True)
class AlertMark:
    ref: str
    observed: datetime
    moment: datetime
    data: Row
    hits: int
    action: str | None = None
    until: datetime | None = None

    @property
    def summary(self) -> str:
        return self.data.get("message") or "当时未留存说明"

    @property
    def merged(self) -> str | None:
        return f"合并 {self.hits} 次，按最后一次提醒排列" if self.hits > 1 else None


def marks(
    db: DuckDBClient,
    owner: str,
    symbol: str,
    *,
    until: datetime,
    start: datetime | None = None,
    end: datetime | None = None,
) -> list[AlertMark]:
    """Range is for observations. Feedback on the same observation can arrive after the exit."""
    floor, ceiling = start or datetime(1, 1, 1), min(until, end) if end else until
    params = [owner, symbol, floor, ceiling]
    alerts: dict[tuple[str, datetime], AlertMark] = {}
    actions = []
    for row in db.fetchall_dicts(
        """SELECT event_id,last_at,payload,hits,priority FROM user_alert_history
           WHERE user_id=? AND symbol=? AND market='CN_A' AND last_at BETWEEN ? AND ?""",
        params,
    ):
        moment = row["last_at"]
        alerts[(row["event_id"], moment)] = AlertMark(
            "alert/" + row["event_id"],
            moment,
            moment,
            {**json.loads(row["payload"]), "priority": row["priority"]},
            row["hits"],
        )
    for row in db.fetchall_dicts(
        """SELECT event_id,action_id,observed_at,payload,hits,action,snooze_until,recorded_at
           FROM user_alert_actions
           WHERE user_id=? AND symbol=? AND market='CN_A' AND observed_at BETWEEN ? AND ?
             AND recorded_at BETWEEN observed_at AND ?
           ORDER BY recorded_at,action_id""",
        [*params, until],
    ):
        observed, at = row["observed_at"], row["recorded_at"]
        data = json.loads(row["payload"])
        # The inbox may have merged a later price or the original may be outside its retention.
        alerts.setdefault(
            (row["event_id"], observed),
            AlertMark(
                "seen/" + row["event_id"] + "/" + observed.isoformat(), observed, observed, data, row["hits"]
            ),
        )
        if row["action"] in ACTIONS:
            actions.append(
                AlertMark(
                    "action/" + row["action_id"],
                    observed,
                    at,
                    data,
                    row["hits"],
                    ACTIONS[row["action"]],
                    row["snooze_until"] if row["action"] == "later" else None,
                )
            )
    return [*alerts.values(), *actions]
