"""Protect a single confirmed paper order from a lost response or double tap."""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from datetime import datetime

from fastapi import HTTPException

from app.domains.us_options.schemas import UsPositionCreateRequest
from app.storage.duckdb_client import DuckDBClient


def begin_order(
    tx: DuckDBClient, owner: str, request: UsPositionCreateRequest, now: datetime
) -> tuple[list[str], bool]:
    """Claim the submission in the same transaction as every leg. Retain only IDs and a digest."""
    if not owner.strip() or owner == "user-demo-trader":
        raise HTTPException(403, "请使用个人账户记录模拟交易")
    ids = ["pos-" + uuid.uuid4().hex[:24] for _ in range(len(request.legs or [request]))]
    if request.request_id is None:  # Older clients do not support retry keys.
        return ids, True
    payload = json.dumps(request.model_dump(mode="json"), sort_keys=True, allow_nan=False)
    digest = hashlib.sha256((owner + "\n" + payload).encode()).hexdigest()
    created = tx.execute_returning_one(
        """INSERT INTO user_us_position_receipts(user_id, request_id, digest, position_ids, created_at)
           VALUES (?, ?, ?, ?, ?) ON CONFLICT(user_id,request_id) DO NOTHING RETURNING request_id""",
        [owner, request.request_id, digest, json.dumps(ids), now],
    )
    if created:
        return ids, True
    existing = tx.fetchone_dict(
        "SELECT digest,position_ids FROM user_us_position_receipts WHERE user_id=? AND request_id=?",
        [owner, request.request_id],
    )
    if not existing or not hmac.compare_digest(existing["digest"], digest):
        raise HTTPException(409, "此次开仓已有其他记录，请刷新账本后核对")
    return json.loads(existing["position_ids"]), False
