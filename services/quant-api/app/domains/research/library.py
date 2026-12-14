"""A material is a member-owned immutable snapshot. References always specify an exact version."""

from __future__ import annotations

import hashlib
import json
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import Field

from app.domains.account.theses import versions
from app.domains.audit.logger import write_audit_log
from app.domains.monitor.preferences import Row, stamp, utcnow
from app.domains.strategy.experiments import Input, available_days
from app.domains.strategy.notebook import Key, Revision
from app.storage.duckdb_client import DuckDBClient

Symbol = Annotated[str, Field(pattern=r"^\d{6}\.(SH|SZ|BJ)$")]
Title = Annotated[str, Field(min_length=1, max_length=140, pattern=r"^[^\x00-\x1f]+$")]
Kind = Literal["text", "chart", "clip", "note", "report", "answer"]


class Ref(Input):
    key: Key
    revision: int = Field(ge=1, lt=2**31 - 1)


class Material(Input):
    key: Key
    revision: Revision = 0
    title: Title
    kind: Kind
    symbol: Symbol | None = None
    body: str = Field(default="", max_length=80000)
    source: str = Field(default="", max_length=260)
    source_id: str = Field(default="", max_length=80)
    source_revision: int | None = Field(default=None, ge=1, lt=2**31 - 1)
    confirmed: Literal[True]


class Archive(Ref):
    archive: bool


class Search(Input):
    term: str = Field(default="", max_length=120)
    archived: bool = False
    symbol: Symbol | None = None
    kind: Kind | None = None
    offset: int = Field(default=0, ge=0, le=1000000)


def conflict() -> HTTPException:
    return HTTPException(409, "资料或版本有变动，请刷新后重新核对")


def missing() -> HTTPException:
    return HTTPException(404, "未找到可用的个人资料")


def audit(db: DuckDBClient, owner: str, key: str, action: str) -> None:
    write_audit_log(
        db,
        category="user_action",
        action=action,
        actor_user_id=owner,
        resource_type="personal_research",
        resource_id=key,
    )


def _material(row: Row, *, brief: bool = False) -> Row:
    data = json.loads(row["payload"])
    return {
        "key": row["material_id"],
        "revision": row["revision"],
        "archived": row["archived"],
        "kind": row["kind"],
        "title": row["title"],
        "symbol": row["symbol"],
        "recorded_at": stamp(row["recorded_at"]),
        "preview": data["body"][:128],
        "source": data["source"],
        "digest": data["digest"],
        **({} if brief else data),
    }


def search(db: DuckDBClient, owner: str, spec: Search) -> list[Row]:
    filters = ["n=1", "archived=?"]
    args: list = [owner, spec.archived]
    for field, value in (("symbol", spec.symbol), ("kind", spec.kind)):
        if value:
            filters.append(field + "=?")
            args.append(value)
    if spec.term:
        filters.append("position(lower(?) in lower(title || ' ' || coalesce(symbol,'') || ' ' || payload))>0")
        args.append(spec.term)
    rows = db.fetchall_dicts(
        """SELECT * FROM (
             SELECT *,ROW_NUMBER() OVER(PARTITION BY material_id ORDER BY revision DESC) AS n
             FROM user_research_materials WHERE user_id=?
           ) latest WHERE """
        + " AND ".join(filters)
        + " ORDER BY recorded_at DESC,material_id LIMIT 30 OFFSET ?",
        [*args, spec.offset],
    )
    return [_material(r, brief=True) for r in rows]


def versions_of(db: DuckDBClient, owner: str, key: str, before: int | None = None) -> list[Row]:
    rows = db.fetchall_dicts(
        """SELECT * FROM user_research_materials WHERE user_id=? AND material_id=? AND revision<?
           ORDER BY revision DESC LIMIT 20""",
        [owner, key, before or 2147483647],
    )
    return [_material(r, brief=True) for r in rows]


def read(db: DuckDBClient, owner: str, key: str, revision: int | None = None) -> Row:
    rows = db.fetchone_dict(
        """SELECT * FROM user_research_materials WHERE user_id=? AND material_id=? """
        + ("AND revision=? " if revision else "")
        + "ORDER BY revision DESC LIMIT 1",
        [owner, key, revision] if revision else [owner, key],
    )
    if not rows:
        raise missing()
    return _material(rows)


def usable(db: DuckDBClient, owner: str, ref: Ref) -> Row:
    row = read(db, owner, ref.key)
    if row["archived"] or row["revision"] != ref.revision:
        raise conflict()
    return row


def _chart(db: DuckDBClient, symbol: str | None, day: str) -> Row:
    days = available_days(db)
    if not symbol or day not in days:
        raise HTTPException(422, "请选择有效的股票和已收盘日期")
    window = days[days.index(day) : days.index(day) + 60]
    rows = db.fetchall_dicts(
        """SELECT CAST(trade_date AS VARCHAR) AS day,open,high,low,close,amount_yi
             FROM screener_daily_snapshot WHERE symbol=? AND trade_date BETWEEN ? AND ?
             ORDER BY trade_date""",
        [symbol, window[-1], day],
    )
    from app.domains.market.pulse_fields import observed

    bars = {r["day"]: {k: observed(v, positive=True) for k, v in r.items() if k != "day"} for r in rows}
    if not bars.get(day, {}).get("close"):
        raise HTTPException(422, "当日没有可信收盘价")
    return {"dates": window[::-1], "bars": [bars.get(d) for d in window[::-1]]}


def sources(db: DuckDBClient, owner: str, kind: Literal["clip", "note"], offset: int) -> list[Row]:
    if kind == "clip":
        rows = db.fetchall_dicts(
            """SELECT clip_id AS id,title,created_at FROM intel_clips WHERE user_id=?
               ORDER BY created_at DESC,clip_id LIMIT 30 OFFSET ?""",
            [owner, offset],
        )
    else:
        rows = db.fetchall_dicts(
            """SELECT note_id AS id,title,created_at,symbol FROM user_research_notes WHERE user_id=?
               ORDER BY created_at DESC,note_id LIMIT 30 OFFSET ?""",
            [owner, offset],
        )
    return [{**r, "created_at": stamp(r["created_at"])} for r in rows]


def snapshot(db: DuckDBClient, owner: str, m: Material) -> Row:
    kind = m.kind
    chart = None
    body, source, symbol = m.body, m.source, m.symbol
    if kind == "chart":
        chart = _chart(db, symbol, m.source_id)
        source = "未复权日线 · 截至 " + m.source_id
        body = f"{symbol} · {source} · 收盘 {chart['bars'][-1]['close']:.2f} 元\n{body}".strip()
    elif kind == "note":
        v = versions(db, owner, m.source_id, None)[0]
        d = v["draft"]
        source = f"私人笔记 · 第 {v['revision']} 版 · " + v["recorded_at"]
        body = "\n".join(
            t
            for t in (
                d["title"],
                d["thesis"],
                d["evidence"],
                "已知反证　" + d.get("opposing", ""),
                "失效条件　" + d["counter"],
            )
            if t
        )
        symbol = d["symbol"]
    elif kind == "clip":
        r = db.fetchone_dict(
            """SELECT title,raw_text,source_platform,trade_date FROM intel_clips
            WHERE user_id=? AND clip_id=?""",
            [owner, m.source_id],
        )
        if not r:
            raise missing()
        body = (r["title"] + "\n" + (r["raw_text"] or "")).strip()
        source = "私人剪报 · " + r["source_platform"] + " · " + str(r["trade_date"])
    elif kind == "report":
        from app.domains.research.jobs import report_source

        body, source, symbol = report_source(db, owner, m.source_id, m.source_revision)
    else:
        source = ("本人摘录" if kind == "text" else "回答摘录 · 待核验") + (" · " + source if source else "")
    if not body or len(body) > 82000 or "\x00" in body or "\x00" in source:
        raise HTTPException(422, "请核对资料内容与长度")
    content = {"body": body, "source": source, "chart": chart, "source_id": m.source_id}
    digest = hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()
    return {"symbol": symbol, "title": m.title, "kind": m.kind, **content, "digest": digest}


def save(db: DuckDBClient, owner: str, change: Material | Archive) -> Row:
    if isinstance(change, Archive):
        data = read(db, owner, change.key)
        if data["archived"] == change.archive or data["revision"] != change.revision:
            raise conflict()
        archived = change.archive
    else:
        data = snapshot(db, owner, change)
        archived = False
    payload = {k: data[k] for k in ("body", "source", "chart", "source_id", "digest")}
    with db.oltp_transaction() as tx:
        last = tx.fetch_scalar(
            "SELECT MAX(revision) FROM user_research_materials WHERE user_id=? AND material_id=?",
            [owner, change.key],
        )
        if (last or 0) != change.revision:
            raise conflict()
        if not tx.execute_returning_one(
            """INSERT INTO user_research_materials
               (user_id,material_id,revision,title,kind,symbol,archived,payload,recorded_at)
               VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING RETURNING revision""",
            [
                owner,
                change.key,
                change.revision + 1,
                data["title"],
                data["kind"],
                data["symbol"],
                archived,
                json.dumps(payload, ensure_ascii=False, allow_nan=False),
                utcnow(),
            ],
        ):
            raise conflict()
    audit(db, owner, change.key, "material_archive" if archived else "material_save")
    return read(db, owner, change.key, change.revision + 1)
