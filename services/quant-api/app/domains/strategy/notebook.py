"""Append-only, member-owned strategy studies and revocable opt-in ranking."""

from __future__ import annotations

import json
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import Field

from app.domains.audit.logger import write_audit_log
from app.domains.monitor.preferences import stamp, utcnow
from app.domains.strategy.experiments import Input, Row, Study, run
from app.storage.duckdb_client import DuckDBClient

Key = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
Revision = Annotated[int, Field(ge=0, lt=2**53)]
Title = Annotated[str, Field(min_length=1, max_length=48, pattern=r"^[^\x00-\x1f]+$")]


class Save(Input):
    experiment_id: Key
    revision: Revision
    label: Title
    study: Study
    digest: str = Field(pattern=r"^[0-9a-f]{64}$")


class Archive(Input):
    experiment_id: Key
    revision: Revision
    action: Literal["archive", "restore"]


class Ranking(Input):
    revision: Revision
    enabled: bool
    exclusions: list[Title] = Field(max_length=40, default_factory=list)


def _title(row: Row) -> Row:
    return {
        "experiment_id": row["experiment_id"], "revision": row["revision"],
        "archived": row["archived"], "label": row["label"], "saved": stamp(row["recorded_at"]),
        "study": json.loads(row["specification"]),
    }


def experiments(db: DuckDBClient, owner: str, key: str | None = None) -> list[Row]:
    if key:
        rows = db.fetchall_dicts(
            """SELECT experiment_id,revision,archived,label,recorded_at,specification
                 FROM user_strategy_experiments WHERE user_id=? AND experiment_id=?
                ORDER BY revision DESC LIMIT 60""", [owner, key],
        )
    else:
        rows = db.fetchall_dicts(
            """SELECT * FROM (
                 SELECT experiment_id,revision,archived,label,recorded_at,specification,
                        row_number() OVER (PARTITION BY experiment_id ORDER BY revision DESC) AS rn
                   FROM user_strategy_experiments WHERE user_id=?
               ) latest WHERE rn=1 ORDER BY archived ASC,recorded_at DESC""", [owner],
        )
    return [_title(r) for r in rows]


def experiment(db: DuckDBClient, owner: str, key: str, rev: int) -> Row:
    row = db.fetchone_dict(
        "SELECT * FROM user_strategy_experiments WHERE user_id=? AND experiment_id=? AND revision=?",
        [owner, key, rev],
    )
    if not row:
        raise HTTPException(404, "找不到这份实验记录")
    return {**_title(row), "result": json.loads(row["result"])}


def record(db: DuckDBClient, owner: str, change: Save | Archive) -> Row:
    key, rev = change.experiment_id, change.revision
    conflict = HTTPException(409, "已有较新版本，请打开最新记录或另存副本")
    previous = experiments(db, owner, key)
    if (previous[0]["revision"] if previous else 0) != rev:
        raise conflict
    if isinstance(change, Save):
        if previous and previous[0]["archived"]:
            raise conflict
        result = run(db, change.study)
        if result["digest"] != change.digest:
            raise HTTPException(409, "条件或行情已经变化，请重新验证再保存")
        mode, label, study = "save", change.label, change.study.model_dump()
    else:
        if not previous or previous[0]["archived"] == (change.action == "archive"):
            raise conflict
        source = experiment(db, owner, key, rev)
        mode, label, study, result = change.action, source["label"], source["study"], source["result"]
    when = utcnow()
    saved = db.execute_returning_one(
        """INSERT INTO user_strategy_experiments
           (user_id,experiment_id,revision,label,archived,specification,result,recorded_at) VALUES (?,?,?,?,?,?,?,?)
           ON CONFLICT(user_id,experiment_id,revision) DO NOTHING RETURNING revision""",
        [owner, key, rev + 1, label, mode == "archive", json.dumps(study, allow_nan=False),
         json.dumps(result, ensure_ascii=False, allow_nan=False, separators=(",", ":")), when],
    )
    if not saved:
        raise conflict
    write_audit_log(
        db, category="user_action", action="experiment_" + mode, actor_user_id=owner,
        resource_type="strategy_experiment", resource_id=key, detail={"revision": rev + 1},
    )
    return {"experiment_id": key, "revision": rev + 1, "archived": mode == "archive", "saved": stamp(when),
            "label": label, "study": study}


def preference(db: DuckDBClient, owner: str) -> Row:
    row = db.fetchone_dict(
        "SELECT revision,enabled,exclusions FROM user_screen_preferences WHERE user_id=? ORDER BY revision DESC LIMIT 1",
        [owner],
    )
    if not row:
        return {"revision": 0, "enabled": False, "exclusions": []}
    return {**row, "exclusions": json.loads(row["exclusions"])}


def consent(db: DuckDBClient, owner: str, change: Ranking) -> Row:
    """Revoking ranking removes the latest exclusions as well. No list of interests is retained."""
    conflict = HTTPException(409, "其他窗口已更新选股偏好，请重新打开核对")
    if preference(db, owner)["revision"] != change.revision:
        raise conflict
    excludes = list(dict.fromkeys(change.exclusions)) if change.enabled else []
    created = db.execute_returning_one(
        """INSERT INTO user_screen_preferences(user_id,revision,enabled,exclusions,recorded_at)
           VALUES (?,?,?,?,?) ON CONFLICT(user_id,revision) DO NOTHING RETURNING revision""",
        [owner, change.revision + 1, change.enabled, json.dumps(excludes, ensure_ascii=False), utcnow()],
    )
    if not created:
        raise conflict
    write_audit_log(
        db, category="user_action", action="screen_consent", actor_user_id=owner, resource_type="screen_ranking",
        detail={"enabled": change.enabled, "revision": change.revision + 1},
    )
    return {"revision": change.revision + 1, "enabled": change.enabled, "exclusions": excludes}
