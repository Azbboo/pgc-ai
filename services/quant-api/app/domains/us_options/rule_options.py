"""Only a documented, explicitly confirmed trigger can request a plan interruption."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException

from app.domains.us_options.schemas import UsMonitorRuleCreateRequest
from app.engines.us_options.flow_detector import parse_occ_symbol


def details(raw: object) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw.copy()
    try:
        data = json.loads(str(raw or "{}"))
    except (ValueError, TypeError):
        return {}
    return data if isinstance(data, dict) else {}


def approved(row: dict) -> bool:
    return bool(row.get("note") and details(row.get("meta_json")).get("confirmed_plan") is True)


def configure(raw: object, note: str, confirm: bool, *, reactivate: bool = False) -> str:
    if confirm and not note.strip():
        raise HTTPException(422, "请记录确认计划的依据")
    extra = details(raw)
    extra["confirmed_plan"] = confirm
    if reactivate:
        extra["active_since"] = datetime.now(UTC).isoformat()
    elif not extra.get("active_since"):
        extra.pop("active_since", None)
    return json.dumps(extra, ensure_ascii=False, allow_nan=False)


def validate_identity(req: UsMonitorRuleCreateRequest, sym: str, ul: str) -> None:
    parsed = parse_occ_symbol(sym)
    if req.rule_type.startswith("OPTION_"):
        if not parsed or parsed[0] != ul or req.asset_class != "OPTION":
            raise HTTPException(422, "请核对合约、标的和规则类型")
    elif parsed or sym != ul or req.asset_class == "OPTION":
        raise HTTPException(422, "该规则应填写正股或基金代码")
    threshold_ok(req.rule_type, req.threshold)


def threshold_ok(kind: str, value: float) -> None:
    if not 0.0001 <= value <= 1_000_000 or ("_IV_" in kind and value > 20):
        raise HTTPException(422, "请核对价格或波动率的范围")
