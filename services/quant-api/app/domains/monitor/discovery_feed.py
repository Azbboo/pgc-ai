"""A pull-only, bounded discovery feed. Feedback and saved evidence belong to one account."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Literal, Self

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domains.audit.logger import write_audit_log
from app.domains.cross_market.clocks import cn_time
from app.domains.cross_market.service import arena_clusters, pulse_rows, resolve_pulses
from app.domains.cross_market.subtheme_catalog import BY_CODE
from app.domains.cross_market.subtheme_pulse import STAGES, active_subtheme, is_second_wave
from app.domains.market.pulse_fields import observed
from app.domains.monitor.discovery_review import evaluation_day, observe
from app.domains.monitor.market_shifts import (
    CN,
    days_through,
    fingerprint,
    focus_symbols,
    session_floor,
    shifts,
)
from app.domains.monitor.overnight import overnight
from app.domains.monitor.preferences import Row, preferences, stamp
from app.storage.duckdb_client import DuckDBClient


def _latest(db: DuckDBClient, owner: str, event: str | None = None) -> list[Row]:
    clause = "AND event_id=?" if event else ""
    return db.fetchall_dicts(
        f"""SELECT * FROM (
              SELECT *,row_number() OVER (PARTITION BY event_id ORDER BY revision DESC) AS n
              FROM user_discovery_decisions WHERE user_id=? AND market='CN_A' {clause}
            ) d WHERE n=1 ORDER BY recorded_at DESC, event_id""",
        [owner, event] if event else [owner],
    )


def _item(raw: Row, focus: set[str], revision: int = 0) -> Row:
    related = [c for c in raw["_members"] if c in focus]
    item = {k: v for k, v in raw.items() if not k.startswith("_")}
    item.update(
        symbols=list(dict.fromkeys(related + raw["_members"]))[:5],
        matched=related[:5],
        revision=revision,
    )
    item["receipt"] = fingerprint(item)
    return item


def _pulse_members(pulse: Row) -> list[str]:
    try:
        items = json.loads(pulse.get("top_members_json") or "[]")
    except (TypeError, ValueError):
        return []
    if not isinstance(items, list):
        return []
    return [r["symbol"] for r in items if isinstance(r, dict) and isinstance(r.get("symbol"), str)]


def ignition_discoveries(db: DuckDBClient, now: datetime, days: list) -> list[Row]:
    if not days:
        return []
    day = days[0]
    live_only = cn_time(now).date() == cn_time().date()
    pulses = pulse_rows(db, day, now, live_only=live_only)
    groups = {
        c["cluster_code"]: c
        for c in arena_clusters(db, day, cutoff_cn=now, pulses=pulses, live_only=live_only)
        if c["cluster_kind"] == "SUBTHEME"
    }
    by_code = {p["subtheme_code"]: p for p in pulses}
    # Keep a single receipt per direction, even when both the tape and strategies confirm it.
    _, selected = resolve_pulses(db, day, now, live_only=live_only, published=pulses)
    latent = {d["code"]: d for d in selected}
    codes = [] if latent else [p["subtheme_code"] for p in pulses if active_subtheme(p)]
    result = []
    for code in dict.fromkeys([*latent, *groups, *codes]):
        direction = latent.get(code)
        if not direction and code not in BY_CODE:
            continue
        pulse, group = by_code.get(code, {}), groups.get(code, {})
        pulse = pulse or direction or {}
        stage = pulse.get("stage")
        label = STAGES[stage] if stage in ("EARLY_IGNITION", "FERMENTING") else "策略集群共振"
        evidence = []
        if (gain := observed(pulse.get("avg_pct"))) is not None:
            evidence.append(f"板块平均涨幅 {gain:+.2f}%")
        if (red := observed(pulse.get("red_ratio_pct"))) is not None:
            evidence.append(f"红盘占比 {red:.1f}%")
        count = group.get("stock_count", pulse.get("strategy_cluster_cnt") or 0)
        if group:
            evidence.append(f"策略集中选出 {count} 只")
        if not evidence:
            continue
        caution = "留意成交能否持续，核对板块内个股是否同步走强。"
        if stage == "CROWDED":
            caution = "近二十日涨幅偏大，谨防高位拥挤。"
        elif stage and is_second_wave(pulse):
            label = "主线发酵 · 二波共振"
            caution = "近二十日累计偏强，回调后再度走强，留意高位分歧。"
        members = [*group.get("symbols", []), *_pulse_members(pulse)]
        extra = {}
        if direction:
            name, label = direction["name"], direction["wave_label"]
            picks = [dict(symbol=r["symbol"], name=r["name"], pct_chg=r["pct_chg"],
                          wave_label=label, reason=r["latent_reason"]) for r in direction["picks"]]
            extra = dict(wave=direction["wave"], latent_picks=picks)
            members = [*(r["symbol"] for r in picks), *members, *direction["members"]]
        else:
            name = BY_CODE[code].name
        result.append(
            dict(
                id=fingerprint("subtheme_ignition", day.isoformat(), code),
                kind="sector",
                day=day.isoformat(),
                sector=code,
                direction=1,
                title=f"{name} · {label}",
                **extra,
                basis=f"{day}，" + "，".join(evidence) + "。",
                caution=caution,
                source="细分板块与策略选股",
                _members=list(dict.fromkeys(members)),
            )
        )
        if len(result) == 3:
            break
    return result


def _sources(db: DuckDBClient, now: datetime) -> tuple[list, Row, list[Row]]:
    days = days_through(db, now.astimezone(CN).date())
    window = overnight(db, now, days)
    # Keep overnight moves visible on busy news days without bypassing member decisions.
    events = window["items"]
    trends = [r for r in events if r["title"].startswith("美股板块隔夜趋势映射")]
    news = [r for r in events if r not in trends]
    domestic = ignition_discoveries(db, now, days)
    leading = (
        news[:1] + trends[:1] + domestic + news[1:2] + trends[1:2] if domestic else news[:2] + trends[:2]
    )
    return days, window, leading + news[2:] + trends[2:] + shifts(db, days)


def read_feed(db: DuckDBClient, owner: str, *, now: datetime | None = None) -> Row:
    now = now or datetime.now(UTC)
    limit = preferences(db, owner)["settings"]["discoveries"]
    days, window, candidates = _sources(db, now)
    focus = focus_symbols(db, owner)
    decisions = {r["event_id"]: r for r in _latest(db, owner)}
    items: list[Row] = []
    for r in candidates:
        decision = decisions.get(r["id"])
        if decision and decision["choice"] != "clear":
            continue
        items.append(_item(r, focus, decision["revision"] if decision else 0))
    related = [r for r in items if r["matched"]]
    outside = [r for r in items if not r["matched"]]
    picks = related[: max(0, limit - int(bool(outside)))]
    picks.extend(outside[: limit - len(picks)])
    archive = []
    dates = {}
    for d in decisions.values():
        if d["choice"] == "clear":
            continue
        original = json.loads(d["snapshot"])
        saved = d["recorded_at"]
        observation = None
        if d["choice"] in ("follow", "wait"):
            key = session_floor(saved.replace(tzinfo=UTC))
            if key not in dates:
                dates[key] = evaluation_day(db, saved, now)
            observation = observe(db, original, dates[key])
        archive.append(
            {
                **original,
                "revision": d["revision"],
                "choice": d["choice"],
                "comment": d["comment_text"],
                "saved": stamp(saved),
                "observation": observation,
            }
        )
        if len(archive) == 30:
            break
    return {
        "as_of": stamp(now),
        "day": str(days[0]) if days else None,
        "limit": limit,
        "items": picks,
        "archive": archive,
        "overnight": {**window, "items": [i for i in items if i["kind"] == "overnight"][:5]},
    }


class DiscoveryChoice(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    event_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    receipt: str = Field(pattern=r"^[0-9a-f]{32}$")
    revision: int = Field(ge=0, lt=2**63 - 1)
    choice: Literal["follow", "wait", "skip", "clear"]
    comment: str = Field(default="", max_length=400)

    @model_validator(mode="after")
    def valid(self) -> Self:
        if self.choice == "follow" and not self.comment:
            raise ValueError("记下这次想核对的判断")
        if self.choice != "follow" and self.comment:
            raise ValueError("请核对操作")
        return self


def decide(db: DuckDBClient, owner: str, action: DiscoveryChoice, *, now: datetime | None = None) -> Row:
    now = now or datetime.now(UTC)
    existing = _latest(db, owner, action.event_id)
    previous = existing[0] if existing else {}
    stale = HTTPException(409, "线索或处理状态已变化，请刷新后核对")
    if previous.get("revision", 0) != action.revision:
        raise stale
    if action.choice == "clear":
        if not previous or previous["choice"] == "clear":
            raise stale
        item = json.loads(previous["snapshot"])
    else:
        if previous.get("choice", "clear") != "clear":
            raise stale
        _, _, candidates = _sources(db, now)
        current = next((r for r in candidates if r["id"] == action.event_id), None)
        if not current:
            raise stale
        if action.choice == "wait" and current["kind"] != "sector" and current.get("sector") not in BY_CODE:
            raise stale
        item = _item(current, focus_symbols(db, owner), action.revision)
    if action.receipt != item["receipt"]:
        raise stale
    saved = db.execute_returning_one(
        """INSERT INTO user_discovery_decisions
           (user_id,market,event_id,revision,choice,comment_text,snapshot,recorded_at)
           VALUES (?,'CN_A',?,?,?,?,?,?)
           ON CONFLICT(user_id,market,event_id,revision) DO NOTHING RETURNING revision""",
        [
            owner,
            action.event_id,
            action.revision + 1,
            action.choice,
            action.comment,
            json.dumps(item, ensure_ascii=False, allow_nan=False),
            now.astimezone(UTC).replace(tzinfo=None),
        ],
    )
    if not saved:
        raise stale
    write_audit_log(
        db,
        category="user_action",
        action="discovery_" + action.choice,
        actor_user_id=owner,
        resource_type="discovery",
        resource_id=action.event_id,
        detail={"revision": saved["revision"]},
    )
    return saved
