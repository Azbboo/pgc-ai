"""Append-only personal event plans, bilateral links, and dated review receipts."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal, Self
from urllib.parse import urlsplit

from fastapi import HTTPException
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from app.config import Settings
from app.domains.audit.logger import write_audit_log
from app.domains.market.link_evidence import links
from app.domains.market.reaction import outcome
from app.domains.market.sessions import CN
from app.domains.us_options.directory import archive, find
from app.domains.us_options.earnings_window import reaction
from app.domains.us_options.filings import public_reports
from app.storage.duckdb_client import DuckDBClient

Row = dict[str, Any]
StudyId = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    study_id: StudyId


class StudyPlan(Request):
    action: Literal["record"]
    revision: Literal[0]
    kind: Literal["filing", "event", "plan"]
    us: str = Field(pattern=r"^[A-Z0-9][A-Z0-9.:-]{0,15}$")
    cn: str = Field(default="", pattern=r"^([0-9]{6}\.(SH|SZ|BJ))?$")
    caption: str = Field(max_length=120, default="")
    at: AwareDatetime | None = None
    url: str = Field(max_length=500, default="")
    accession: str = Field(max_length=20, default="")
    direction: Literal["higher", "lower", "unknown"]
    thesis: str = Field(min_length=1, max_length=1000)
    risk: str = Field(min_length=1, max_length=500)
    propagation: str = Field(default="", max_length=220)

    @model_validator(mode="after")
    def valid(self) -> Self:
        if self.kind == "filing":
            if not self.accession or self.at or self.url or self.caption:
                raise ValueError("披露原文和时间由记录确定")
        elif self.accession or not self.caption or self.at is None:
            raise ValueError("请填写事件与时间")
        if self.kind == "event" and not self.url:
            raise ValueError("请附原始出处")
        if self.url:
            link = urlsplit(self.url)
            if (
                not self.url.startswith("https://")
                or not link.hostname
                or link.username
                or link.password
                or link.query
                or link.port
                or re.search(r"[\s\\@]", self.url)
                or (link.fragment and not re.fullmatch(r"page=\d+", link.fragment))
            ):
                raise ValueError("请使用没有登录信息、查询参数的公开资料地址")
        return self


class StudyReview(Request):
    action: Literal["review", "archive", "restore"]
    revision: int = Field(ge=1, lt=1000000, strict=True)
    result: Literal["consistent", "different", "uncertain"] = "uncertain"
    note: str = Field(max_length=1000, default="")

    @model_validator(mode="after")
    def valid(self) -> Self:
        if self.action == "review" and not self.note:
            raise ValueError("请先记下验证依据")
        if self.action != "review" and (self.note or self.result != "uncertain"):
            raise ValueError("请分开保存核验与归档")
        return self


Plan = StudyPlan
Review = StudyReview
Change = Annotated[StudyPlan | StudyReview, Field(discriminator="action")]


def original(db: DuckDBClient, owner: str, settings: Settings, plan: Plan, now: datetime) -> Row:
    issuer = find(db, settings, plan.us)
    data = plan.model_dump(mode="json", exclude={"action", "revision", "study_id"})
    data.update(issuer=issuer.model_dump(), name="", relation=None)
    at = plan.at
    if plan.kind == "filing":
        if issuer.access != "core":
            raise HTTPException(403, "当前标的未开放财报联动")
        records, _ = public_reports(issuer, settings, now)
        record = next((r for r in records if r.accession == plan.accession), None)
        if not record:
            raise HTTPException(409, "未找到匹配的已公开披露，请刷新")
        at = record.accepted_et
        data.update(
            caption=f"{plan.us} · {record.fiscal_year} 财年第{record.quarter}季业绩",
            url=record.root + record.document,
            filing=record.model_dump(mode="json"),
        )
    if not at or at.year < 1971 or at > now + timedelta(days=370) or (plan.kind == "event" and at > now):
        raise HTTPException(422, "请核对事件时间。待公布的事件请存为计划")
    if plan.kind == "plan" and at <= now:
        raise HTTPException(422, "计划时间须晚于当前时刻，已发生的事件请附原文")
    data["at"] = at.astimezone(UTC).isoformat()
    if plan.cn:
        name = db.fetch_scalar("SELECT name FROM stock_directory WHERE symbol=?", [plan.cn])
        if not name:
            raise HTTPException(404, "未在本地目录查到该股票，请核对代码")
        proof = next(
            (
                r
                for r in links(db, settings, now)
                if r.cn == plan.cn and r.us == plan.us and r.day < at.astimezone(CN).date()
            ),
            None,
        )
        if not proof and not plan.propagation:
            raise HTTPException(422, "这组标的缺少当时可用的关联依据，请写下推测的传导路径")
        data.update(name=name, relation=proof.model_dump(mode="json") if proof else None)
    return data


def check(db: DuckDBClient, settings: Settings, item: Row, saved: datetime, now: datetime) -> Row:
    event = datetime.fromisoformat(item["at"])
    response: Row = {"cn": None, "us": None}
    if item["cn"]:
        response["cn"] = outcome(db, settings, item["cn"], item["name"], event, now, saved).model_dump(
            mode="json"
        )
    if item["issuer"]["access"] == "core":
        try:
            current = find(db, settings, item["us"])
        except HTTPException:
            return response
        if current.access == "core" and current.cik == item["issuer"]["cik"]:
            # For future events, show no later result or market lookup before the announced window.
            sample = reaction(archive(settings) if now >= event else None, item["us"], event, now)
            response["us"] = sample.model_dump(mode="json")
            response["us"]["retrospective"] = saved >= event
    return response


def _read(
    db: DuckDBClient, owner: str, *, us: str = "", cn: str = "", key: str = "", offset: int = 0
) -> dict[str, list[Row]]:
    filters = ["user_id=?"]
    args: list[Any] = [owner]
    for col, value in (("us_symbol", us), ("cn_symbol", cn), ("study_id", key)):
        if value:
            filters.append(f"{col}=?")
            args.append(value)
    matching = " AND ".join(filters)
    rows = db.fetchall_dicts(
        f"""
        WITH selected AS (
            SELECT study_id,max(recorded_at) AS latest FROM user_market_studies
            WHERE {matching} GROUP BY study_id ORDER BY latest DESC,study_id LIMIT 21 OFFSET ?
        )
        SELECT e.study_id,e.action,e.revision,e.payload,e.recorded_at FROM user_market_studies e
        JOIN selected s ON e.study_id=s.study_id WHERE e.user_id=?
        ORDER BY s.latest DESC,e.study_id,e.revision""",
        [*args, offset, owner],
    )
    records: dict[str, list[Row]] = {}
    for row in rows:
        records.setdefault(row["study_id"], []).append(
            dict(
                revision=row["revision"],
                action=row["action"],
                recorded_at=row["recorded_at"].replace(tzinfo=UTC).isoformat(),
                data=json.loads(row["payload"]),
            )
        )
    return records


def list_studies(
    db: DuckDBClient,
    owner: str,
    settings: Settings,
    *,
    us: str = "",
    cn: str = "",
    offset: int = 0,
    now: datetime | None = None,
) -> Row:
    now = now or datetime.now(UTC)
    records = _read(db, owner, us=us, cn=cn, offset=offset)
    rows = []
    for key, trail in list(records.items())[:20]:
        saved = datetime.fromisoformat(trail[0]["recorded_at"])
        data = trail[0]["data"]
        rows.append(
            dict(
                study_id=key,
                revision=trail[-1]["revision"],
                archived=trail[-1]["action"] == "archive",
                original=data,
                saved=saved.isoformat(),
                trail=trail[1:],
                observation=check(db, settings, data, saved, now),
            )
        )
    return dict(rows=rows, more=len(records) > 20, offset=offset, as_of=now.isoformat())


def save(
    db: DuckDBClient, owner: str, settings: Settings, body: Change, *, now: datetime | None = None
) -> Row:
    now = now or datetime.now(UTC)
    key = body.study_id
    conflict = HTTPException(409, "记录已变化，请刷新后再核对")
    if isinstance(body, Plan):
        payload = original(db, owner, settings, body, now)
        payload["baseline"] = check(db, settings, payload, now, now)
        us, cn = body.us, body.cn
    else:
        trail = _read(db, owner, key=key).get(key)
        if not trail:
            raise HTTPException(404, "未找到该项个人研究")
        if trail[-1]["revision"] != body.revision or (trail[-1]["action"] == "archive") != (
            body.action == "restore"
        ):
            raise conflict
        start = trail[0]["data"]
        us, cn = start["us"], start["cn"]
        payload = {}
        if body.action == "review":
            saved = datetime.fromisoformat(trail[0]["recorded_at"])
            sample = check(db, settings, start, saved, now)
            evidence = sample["cn"] if cn else sample["us"]
            complete = evidence and (
                evidence.get("status") == "closed" if cn else evidence.get("pct") is not None
            )
            if body.result != "uncertain" and not complete:
                raise HTTPException(422, "目标收盘资料不足，可先记为待核验")
            payload = dict(result=body.result, note=body.note, observation=sample)
    revision = body.revision + 1
    if not db.execute_returning_one(
        """INSERT INTO user_market_studies
        (user_id,study_id,revision,us_symbol,cn_symbol,action,payload,recorded_at) VALUES (?,?,?,?,?,?,?,?)
        ON CONFLICT(user_id,study_id,revision) DO NOTHING RETURNING revision""",
        [
            owner,
            key,
            revision,
            us,
            cn,
            body.action,
            json.dumps(payload, ensure_ascii=False, allow_nan=False),
            now.astimezone(UTC).replace(tzinfo=None),
        ],
    ):
        raise conflict
    write_audit_log(
        db,
        category="user_action",
        action="market_study_" + body.action,
        actor_user_id=owner,
        resource_type="market_study",
        resource_id=key,
        detail={"revision": revision},
    )
    return {"study_id": key, "revision": revision}
