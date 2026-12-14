"""Opt-in interruptions and durable, account- and market-scoped away windows."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, Self
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domains.audit.logger import write_audit_log
from app.domains.monitor.mutation import editing_rules
from app.storage.duckdb_client import DuckDBClient

Market = Literal["CN_A", "US"]
Row = dict[str, Any]


def utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def stamp(at: datetime | None) -> str | None:
    if at is None:
        return None
    if at.tzinfo:
        at = at.astimezone(UTC)
    return at.replace(tzinfo=UTC).isoformat()


def from_stamp(value: str | None) -> datetime | None:
    if value:
        return datetime.fromisoformat(value).astimezone(UTC).replace(tzinfo=None)
    return None


class AlertSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    intensity: Literal["inbox", "risk", "priority"] = "risk"
    cooldown: Literal[5, 15, 30, 60] = 30
    sound: bool = False
    desktop: bool = False
    discoveries: Literal[0, 3, 5, 10] = 3
    single_limit: int | None = Field(default=None, ge=1, le=100)
    industry_limit: int | None = Field(default=None, ge=1, le=100)
    check_unplanned: bool = False
    check_thesis: bool = False
    delayed_watch: bool = False
    quiet_start: str | None = Field(default=None, pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")
    quiet_end: str | None = Field(default=None, pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")

    @model_validator(mode="after")
    def window(self) -> Self:
        if bool(self.quiet_start) != bool(self.quiet_end) or (
            self.quiet_start and self.quiet_start == self.quiet_end
        ):
            raise ValueError("请填写不同的免打扰起止时间")
        return self


class PreferenceChange(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    market: Market
    revision: int = Field(ge=0, le=2**63 - 2)
    action: Literal["configure", "away", "return", "clear", "quiet", "resume"]
    settings: AlertSettings | None = None
    minutes: Literal[15, 60, 240] | None = None
    acknowledge: bool = False
    scope: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")

    @model_validator(mode="after")
    def coherent(self) -> Self:
        if self.scope and self.action != "away":
            raise ValueError("请仅在离席确认时核对清单")
        if self.action == "away" and self.market == "US" and not self.acknowledge:
            raise ValueError("请先核对本次离席监控范围")
        if (self.action == "configure") != (self.settings is not None):
            raise ValueError("请核对提醒设置")
        if (self.action == "quiet") != (self.minutes is not None):
            raise ValueError("请选择免打扰时长")
        return self


def preferences(db: DuckDBClient, owner: str, market: Market = "CN_A") -> Row:
    row = db.fetchone_dict(
        """SELECT revision, payload FROM user_alert_preferences
           WHERE user_id = ? AND market = ? ORDER BY revision DESC LIMIT 1""",
        [owner, market],
    )
    if row:
        saved = json.loads(row["payload"])
        return {
            **saved,
            "settings": {**AlertSettings().model_dump(), **saved["settings"]},
            "revision": row["revision"],
        }
    return {
        "revision": 0,
        "settings": AlertSettings().model_dump(),
        "market": market,
        "quiet_until": None,
        "away_from": None,
        "away_until": None,
    }


def scope_id(rules: list[Row]) -> str:
    """A signed-in reader can check the exact reviewed set, independent of list order."""
    ordered = sorted(json.dumps(r, sort_keys=True, allow_nan=False) for r in rules)
    return hashlib.sha256(json.dumps(ordered).encode()).hexdigest()[:32]


def change_preferences(db: DuckDBClient, owner: str, change: PreferenceChange) -> Row:
    with editing_rules(db, owner) as tx:
        return _change(tx, owner, change)


def _change(db: DuckDBClient, owner: str, change: PreferenceChange) -> Row:
    market, action = change.market, change.action
    current = preferences(db, owner, market)
    conflict = HTTPException(409, "提醒设置已更新，请重新核对")
    if current["revision"] != change.revision:
        raise conflict
    now = utcnow()
    if change.settings:
        current["settings"] = change.settings.model_dump()
    elif action == "away":
        if current.get("away_from") and not current.get("away_until"):
            raise conflict
        if market == "US":
            from app.domains.us_options.night import active_rules

            current["away_rules"] = active_rules(db, owner)
        else:
            from app.domains.monitor.away import snapshot

            current["away_rules"] = snapshot(db, owner)
        if change.scope and scope_id(current["away_rules"]) != change.scope:
            raise HTTPException(409, "盯盘清单已变动，请重新核对后再离席")
        current.pop("away_coverage", None)
        current.update(away_from=stamp(now), away_until=None)
    elif action == "return":
        if not current.get("away_from") or current.get("away_until"):
            raise conflict
        if market == "US":
            from app.domains.us_options.night import night

            summary = night(db, owner, at=now.replace(tzinfo=UTC))
            current["away_coverage"] = {k: summary[k] for k in ("expected", "rules", "limited", "intervals")}
        else:
            from app.domains.monitor.away import coverage

            current["away_coverage"] = coverage(db, owner, current, now)
        current["away_until"] = stamp(now)
    elif action == "clear":
        if not current.get("away_until"):
            raise conflict
        current.pop("away_rules", None)
        current.pop("away_coverage", None)
        current.update(away_from=None, away_until=None)
    elif action == "quiet" and change.minutes:
        current["quiet_until"] = stamp(now + timedelta(minutes=change.minutes))
    elif action == "resume":
        current["quiet_until"] = None
    return save(db, owner, current, action)


def save(db: DuckDBClient, owner: str, current: Row, action: str) -> Row:
    market = current["market"]
    conflict = HTTPException(409, "提醒设置已更新，请重新核对")
    now = utcnow()
    current["revision"] += 1
    saved = db.execute_returning_one(
        """INSERT INTO user_alert_preferences(user_id,market,revision,payload,recorded_at)
           VALUES (?,?,?,?,?) ON CONFLICT(user_id,market,revision) DO NOTHING RETURNING revision""",
        [owner, market, current["revision"], json.dumps(current), now],
    )
    if not saved:
        raise conflict
    write_audit_log(
        db,
        category="user_action",
        action="alert_preferences_" + action,
        actor_user_id=owner,
        resource_type="alert_preferences",
        resource_id=market,
        detail={"revision": current["revision"]},
    )
    return current


def nightly_quiet(options: Row, at: datetime) -> bool:
    start, end = options.get("quiet_start"), options.get("quiet_end")
    if not start or not end:
        return False
    utc = at if at.tzinfo else at.replace(tzinfo=UTC)
    current = utc.astimezone(ZoneInfo("Asia/Shanghai")).strftime("%H:%M")
    return start <= current < end if start < end else current >= start or current < end


def delivery(policy: Row, priority: int, at: datetime) -> dict[str, bool]:
    options = policy["settings"]
    allowed = {"inbox": 0, "risk": 1, "priority": 2}.get(options["intensity"], 0)
    away = bool(policy.get("away_from") and not policy.get("away_until"))
    quiet_until = from_stamp(policy.get("quiet_until"))
    notify = (
        0 < priority <= allowed
        and not away
        and not nightly_quiet(options, at)
        and not (quiet_until and at < quiet_until)
    )
    return {
        "interrupt": notify,
        "desktop": notify and options["desktop"],
        "sound": notify and options["sound"],
    }
