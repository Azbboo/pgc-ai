"""Explicit, revocable summary copies. No private note content or account directory is queried here."""

from __future__ import annotations

import re
import unicodedata
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator, model_validator

from app.storage.duckdb_client import DuckDBClient


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ShareDraft(Payload):
    title: str = Field(min_length=1, max_length=80)
    summary: str = Field(min_length=1, max_length=300)

    @field_validator("title", "summary")
    @classmethod
    def no_contact_or_account_details(cls, value: str) -> str:
        normalized = unicodedata.normalize("NFKC", value)
        compact = re.sub(r"[\s\u200b-\u200f\ufeff]+", "", normalized)
        if not compact or re.search(
            r"@|https?://|www\.|(?:\d[-().]?){8}|账号|账户|密码|邀请码|身份证|手机号|微信|银行卡|"
            r"持仓|仓位|成本价|交割单|可用资金|本金|总资产|盈亏|[¥$]\d|\d[\d,.]*(?:万|亿)?(?:元|股|手)",
            compact,
            re.IGNORECASE,
        ):
            raise ValueError("请移除联系方式、链接、账号和个人交易信息后再分享")
        return value


class ShareRequest(Payload):
    draft: ShareDraft | None
    scope: Literal["circle", "members"] = "circle"
    members: list[str] = Field(default_factory=list, max_length=20)
    expected_share_id: str | None = Field(default=None, max_length=36)

    @field_validator("members")
    @classmethod
    def exact_handles(cls, names: list[str]) -> list[str]:
        cleaned = [name.strip().lower() for name in names]
        if any(not re.fullmatch(r"[a-z0-9_.-]{3,32}", name) for name in cleaned):
            raise ValueError("请逐个输入成员用户名")
        if len(set(cleaned)) != len(cleaned):
            raise ValueError("成员用户名有重复")
        return cleaned

    @model_validator(mode="after")
    def explicit_scope(self) -> ShareRequest:
        if (self.scope == "members") != bool(self.members) or (self.draft is None and self.members):
            raise ValueError("请核对分享范围和成员")
        return self


class ShareReceipt(BaseModel):
    id: str
    note_id: str
    title: str
    summary: str
    shared_at: datetime
    revoked_at: datetime | None
    scope: Literal["circle", "members"]
    members: list[str]


class ShareHistory(BaseModel):
    items: list[ShareReceipt]


archive = TypeAdapter(list[ShareReceipt])


def _archived(row: dict[str, Any]) -> list[ShareReceipt]:
    try:
        return archive.validate_json(row["share_archive"]) if row["share_archive"] else []
    except ValueError:
        raise HTTPException(503, "分享历史暂不可读，请稍后重试") from None


def _current(row: dict[str, Any], revoked: datetime | None = None) -> ShareReceipt | None:
    key = row["share_id"] or row["direct_share_id"]
    if not key:
        return None
    direct = not row["share_id"]
    return ShareReceipt(
        id=key,
        note_id=row["note_id"],
        title=row["direct_title"] if direct else row["share_title"],
        summary=row["direct_summary"] if direct else row["share_summary"],
        shared_at=row["direct_at" if direct else "shared_at"].replace(tzinfo=UTC),
        revoked_at=revoked,
        scope="members" if direct else "circle",
        members=(row["direct_handles"] or []) if direct else [],
    )


_RECEIPT = """SELECT note_id,share_id,share_title,share_summary,shared_at,
              direct_share_id,direct_title,direct_summary,direct_at,direct_handles,share_archive
              FROM user_research_notes WHERE user_id = ?"""


def history(db: DuckDBClient, owner: str) -> ShareHistory:
    rows = db.fetchall_dicts(
        _RECEIPT + " AND (share_id IS NOT NULL OR direct_share_id IS NOT NULL OR share_archive IS NOT NULL)",
        [owner],
    )
    receipts = []
    for row in rows:
        receipts.extend(_archived(row))
        if active := _current(row):
            receipts.append(active)
    return ShareHistory(items=sorted(receipts, key=lambda r: r.shared_at, reverse=True))


FeedFilter = Literal["all", "direct", "circle"]


class SharedSummary(BaseModel):
    id: str
    title: str
    summary: str
    shared_at: datetime
    mine: bool
    direct: bool


class SummaryFeed(BaseModel):
    items: list[SharedSummary]
    more: bool


def feed(db: DuckDBClient, owner: str, audience: FeedFilter, offset: int, limit: int) -> SummaryFeed:
    rows = visible(db, owner, audience=audience, offset=offset, limit=limit + 1)
    return SummaryFeed(
        items=[
            SharedSummary(
                id=row["share_id"],
                title=row["share_title"],
                summary=row["share_summary"],
                mine=row["mine"],
                direct=row["direct"],
                shared_at=row["shared_at"].replace(tzinfo=UTC),
            )
            for row in rows[:limit]
        ],
        more=len(rows) > limit,
    )


def visible(
    db: DuckDBClient, owner: str, *, audience: FeedFilter = "all", offset: int = 0, limit: int | None = None
) -> list[dict[str, Any]]:
    filters = {
        "all": "",
        "circle": " AND n.share_id IS NOT NULL",
        "direct": " AND n.share_id IS NULL AND n.user_id <> ?",
    }
    page = " LIMIT ? OFFSET ?" if limit else ""
    # Only stable member IDs confer access. Handles are deliberately absent from the projection.
    return db.fetchall_dicts(
        """
        SELECT COALESCE(n.share_id,n.direct_share_id) AS share_id,
               CASE WHEN n.share_id IS NOT NULL THEN n.share_title ELSE n.direct_title END AS share_title,
               CASE WHEN n.share_id IS NOT NULL THEN n.share_summary ELSE n.direct_summary END AS share_summary,
               CASE WHEN n.share_id IS NOT NULL THEN n.shared_at ELSE n.direct_at END AS shared_at,
               n.share_id IS NULL AS direct, (n.user_id = ?) AS mine
        FROM user_research_notes n JOIN users u ON u.user_id = n.user_id
        JOIN users viewer ON viewer.user_id = ? AND viewer.status = 'active'
        WHERE u.status = 'active' AND (n.share_id IS NOT NULL OR
              (n.direct_share_id IS NOT NULL AND (n.user_id = ? OR ? = ANY(n.direct_members))))
        """
        + filters[audience]
        + " ORDER BY shared_at DESC,share_id"
        + page,
        [owner, owner, owner, owner]
        + ([owner] if audience == "direct" else [])
        + ([limit, offset] if limit else []),
    )


def _resolve(db: DuckDBClient, owner: str, handles: list[str]) -> list[str]:
    slots = ",".join("?" for _ in handles)
    rows = db.fetchall_dicts(
        f"""SELECT username,user_id FROM users WHERE username IN ({slots})
            AND status = 'active' AND user_id <> ? AND user_id <> 'user-demo-trader'""",
        [*handles, owner],
    )
    targets = {row["username"]: row["user_id"] for row in rows}
    if len(targets) != len(handles):
        raise HTTPException(400, "无法向指定成员分享，请核对用户名，勿填本人")
    return [targets[name] for name in handles]


def change(db: DuckDBClient, owner: str, note_id: str, request: ShareRequest) -> None:
    row = db.fetchone_dict(_RECEIPT + " AND note_id = ?", [owner, note_id])
    if not row:
        raise HTTPException(404, "未找到该研究档案")
    now = datetime.now(UTC)
    draft = request.draft
    active_id = row["share_id"] or row["direct_share_id"]
    if request.expected_share_id and active_id != request.expected_share_id:
        raise HTTPException(409, "分享已变更，请刷新后重试")
    if draft:
        if active_id:
            raise HTTPException(409, "已有分享，请先撤回再更换内容或范围")
        fields = [str(uuid4()), draft.title, draft.summary, now.replace(tzinfo=None)]
        if request.scope == "members":
            member_ids = _resolve(db, owner, request.members)
            update = """direct_share_id = ?,direct_title = ?,direct_summary = ?,direct_at = ?,
                        direct_members = ?,direct_handles = ?"""
            fields.extend([member_ids, request.members])
        else:
            update = "share_id = ?,share_title = ?,share_summary = ?,shared_at = ?"
        expected = "share_id IS NULL AND direct_share_id IS NULL"
    else:
        receipt = _current(row, now)
        if not receipt:
            return
        # Revocation always succeeds even when an older archive is unreadable.
        try:
            records = _archived(row)
        except HTTPException:
            update = "share_archive = share_archive"
            fields = []
        else:
            records.append(receipt)
            update = "share_archive = ?"
            fields = [archive.dump_json(records).decode()]
        update += """,share_id = NULL, share_title = NULL, share_summary = NULL,shared_at = NULL,
                      direct_share_id = NULL,direct_title = NULL,direct_summary = NULL,direct_at = NULL,
                      direct_members = NULL,direct_handles = NULL"""
        expected = "COALESCE(share_id,direct_share_id) = ?"
    params = [*fields, note_id, owner]
    if not draft:
        params.append(active_id)
    changed = db.execute_returning_one(
        f"""UPDATE user_research_notes SET {update} WHERE note_id = ? AND user_id = ?
            AND {expected} RETURNING note_id""",
        params,
    )
    if not changed:
        raise HTTPException(409, "分享状态已变化，请刷新后重试")
