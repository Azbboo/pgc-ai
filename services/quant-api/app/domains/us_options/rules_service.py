"""US Options & GEX Monitor Rules CRUD + Cooldown-Deduplicated Evaluator."""

from __future__ import annotations

import json
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException

from app.domains.audit.logger import write_audit_log
from app.domains.membership.entitlement import (
    enforce_asset_cap,
    get_user_entitlement,
    get_user_quota_lock,
)
from app.domains.us_options.schemas import UsMonitorRuleCreateRequest, UsMonitorRulePatchRequest
from app.domains.us_options.universe_service import normalize_us_symbol
from app.engines.us_options.flow_detector import parse_occ_symbol
from app.infra.redis_client import US_ALERT_CHANNEL, RedisRuntime, get_redis_runtime
from app.storage.duckdb_client import DuckDBClient, get_db
from app.utils.math_safe import safe_float

US_RULE_LABELS: dict[str, str] = {
    "OPTION_PRICE_ABOVE": "合约权利金突破",
    "OPTION_PRICE_BELOW": "合约权利金回落",
    "OPTION_IV_ABOVE": "隐含波动率飙升",
    "OPTION_IV_BELOW": "隐含波动率回落",
    "GEX_WALL_TOUCH": "触及伽马关键墙位",
    "ZERO_GAMMA_CROSS": "穿越零伽马翻转位",
}


def _row_to_rule(r: dict[str, Any], *, over_limit_paused: bool = False) -> dict[str, Any]:
    rtype = str(r.get("rule_type") or "")
    return {
        "rule_id": str(r["rule_id"]),
        "user_id": str(r["user_id"]),
        "market": str(r.get("market") or "US"),
        "asset_class": str(r.get("asset_class") or "OPTION"),
        "symbol": str(r["symbol"]),
        "underlying_symbol": str(r.get("underlying_symbol") or ""),
        "name": str(r.get("name") or r["symbol"]),
        "rule_type": rtype,
        "rule_label": US_RULE_LABELS.get(rtype, rtype),
        "threshold": round(safe_float(r.get("threshold"), 0.0), 4),
        "note": str(r.get("note") or ""),
        "meta_json": str(r.get("meta_json") or ""),
        "enabled": bool(r.get("enabled", True)),
        "over_limit_paused": over_limit_paused,
        "last_triggered_at": str(r["last_triggered_at"]) if r.get("last_triggered_at") is not None else None,
        "created_at": str(r.get("created_at") or ""),
    }


def _compute_active_us_rule_ids(db: DuckDBClient, user_id: str, rows: list[dict[str, Any]]) -> set[str]:
    ent = get_user_entitlement(db, user_id)
    is_unlimited = bool(ent.get("is_admin_bypass"))
    max_rules = max(0, int((ent.get("quotas") or {}).get("max_monitor_rules", 5)))
    enabled_rows = sorted(
        (r for r in rows if bool(r.get("enabled", True))),
        key=lambda r: (str(r.get("created_at") or ""), str(r["rule_id"])),
    )
    return {str(r["rule_id"]) for r in (enabled_rows if is_unlimited else enabled_rows[:max_rules])}


def list_us_monitor_rules(db: DuckDBClient, user_id: str) -> list[dict[str, Any]]:
    rows = db.fetchall_dicts(
        """
        SELECT rule_id, user_id, market, asset_class, symbol, underlying_symbol,
               name, rule_type, threshold, note, meta_json, enabled, last_triggered_at, created_at
        FROM monitor_rules
        WHERE user_id = ? AND market = 'US'
        ORDER BY created_at DESC, rule_id DESC
        """,
        [user_id],
    )
    active_ids = _compute_active_us_rule_ids(db, user_id, rows)
    return [
        _row_to_rule(r, over_limit_paused=(bool(r.get("enabled", True)) and str(r["rule_id"]) not in active_ids))
        for r in rows
    ]


def create_us_monitor_rule(
    db: DuckDBClient,
    user_id: str,
    req: UsMonitorRuleCreateRequest,
    *,
    role: str | None = None,
) -> dict[str, Any]:
    try:
        sym = normalize_us_symbol(req.symbol)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    parsed = parse_occ_symbol(sym)
    ul_raw = req.underlying_symbol.strip() or (parsed[0] if parsed else sym)
    try:
        ul = normalize_us_symbol(ul_raw)[:16]
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    with get_user_quota_lock(user_id):
        current_cnt = int(
            db.fetch_scalar(
                "SELECT COUNT(*) FROM monitor_rules WHERE user_id = ? AND market = 'US'",
                [user_id],
            )
            or 0
        )
        enforce_asset_cap(
            db,
            user_id,
            current_count=current_cnt,
            quota_key="max_monitor_rules",
            role=role,
            item_label="美股盯盘规则",
        )
        rid = f"usrule-{uuid.uuid4().hex[:10]}"
        now = datetime.now(UTC).replace(tzinfo=None)
        meta_str = (
            json.dumps(req.meta_json, ensure_ascii=False)
            if isinstance(req.meta_json, dict)
            else str(req.meta_json or "")
        )
        db.execute(
            """
            INSERT INTO monitor_rules
            (rule_id, user_id, market, asset_class, symbol, underlying_symbol, name,
             rule_type, threshold, note, meta_json, enabled, last_triggered_at, created_at)
            VALUES (?, ?, 'US', ?, ?, ?, ?, ?, ?, ?, ?, TRUE, NULL, ?)
            """,
            [
                rid,
                user_id,
                req.asset_class,
                sym[:32],
                ul,
                (req.name.strip() or sym)[:32],
                req.rule_type,
                round(safe_float(req.threshold, 0.0), 4),
                req.note.strip()[:256],
                meta_str,
                now,
            ],
        )
        write_audit_log(
            db,
            category="user_action",
            action="us_monitor_rule_create",
            actor_user_id=user_id,
            resource_type="monitor_rule",
            resource_id=rid,
            detail={"symbol": sym, "rule_type": req.rule_type, "threshold": req.threshold},
        )
        row = db.fetchone_dict(
            "SELECT rule_id, user_id, market, asset_class, symbol, underlying_symbol, name, "
            "rule_type, threshold, note, meta_json, enabled, last_triggered_at, created_at "
            "FROM monitor_rules WHERE rule_id = ?",
            [rid],
        )
        assert row is not None
        return _row_to_rule(row, over_limit_paused=False)


def patch_us_monitor_rule(
    db: DuckDBClient,
    user_id: str,
    rule_id: str,
    req: UsMonitorRulePatchRequest,
    *,
    role: str | None = None,
) -> dict[str, Any]:
    with get_user_quota_lock(user_id):
        row = db.fetchone_dict(
            "SELECT rule_id, enabled FROM monitor_rules WHERE rule_id = ? AND user_id = ? AND market = 'US'",
            [rule_id, user_id],
        )
        if row is None:
            raise HTTPException(status_code=404, detail="未找到该美股期权监控规则")
        if req.enabled is True and not bool(row.get("enabled")):
            enabled_cnt = int(
                db.fetch_scalar(
                    "SELECT COUNT(*) FROM monitor_rules WHERE user_id = ? AND market = 'US' AND enabled = TRUE",
                    [user_id],
                )
                or 0
            )
            enforce_asset_cap(
                db,
                user_id,
                current_count=enabled_cnt,
                quota_key="max_monitor_rules",
                role=role,
                item_label="已启用美股盯盘规则",
            )

        updates: list[str] = []
        params: list[Any] = []
        if req.enabled is not None:
            updates.append("enabled = ?")
            params.append(bool(req.enabled))
        if req.threshold is not None:
            updates.append("threshold = ?")
            params.append(round(safe_float(req.threshold, 0.0), 4))
        if req.note is not None:
            updates.append("note = ?")
            params.append(req.note.strip()[:256])

        if updates:
            params.extend([rule_id, user_id])
            db.execute(
                f"UPDATE monitor_rules SET {', '.join(updates)} WHERE rule_id = ? AND user_id = ? AND market = 'US'",
                params,
            )
            write_audit_log(
                db,
                category="user_action",
                action="us_monitor_rule_update",
                actor_user_id=user_id,
                resource_type="monitor_rule",
                resource_id=rule_id,
                detail={"enabled": req.enabled, "threshold": req.threshold},
            )
        rules = list_us_monitor_rules(db, user_id)
        updated = next((r for r in rules if r["rule_id"] == rule_id), None)
        assert updated is not None
        return updated


def delete_us_monitor_rule(db: DuckDBClient, user_id: str, rule_id: str) -> dict[str, Any]:
    row = db.fetchone_dict(
        "SELECT rule_id FROM monitor_rules WHERE rule_id = ? AND user_id = ? AND market = 'US'",
        [rule_id, user_id],
    )
    if row is None:
        raise HTTPException(status_code=404, detail="未找到该美股期权监控规则")
    db.execute(
        "DELETE FROM monitor_rules WHERE rule_id = ? AND user_id = ? AND market = 'US'",
        [rule_id, user_id],
    )
    write_audit_log(
        db,
        category="user_action",
        action="us_monitor_rule_delete",
        actor_user_id=user_id,
        resource_type="monitor_rule",
        resource_id=rule_id,
    )
    return {"deleted": True, "rule_id": rule_id}


def _parse_ts_utc(raw: Any) -> datetime | None:
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw.replace(tzinfo=UTC) if raw.tzinfo is None else raw.astimezone(UTC)
    txt = str(raw).strip()
    if not txt:
        return None
    try:
        dt = datetime.fromisoformat(txt.replace("Z", "+00:00"))
        return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)
    except ValueError:
        return None


def _extract_quote_metrics(entry: Any) -> dict[str, float]:
    if isinstance(entry, Mapping):
        px = safe_float(entry.get("price") or entry.get("mid") or entry.get("last"), 0.0)
        iv = safe_float(entry.get("iv") or entry.get("implied_volatility"), 0.0)
        return {"price": px, "iv": iv}
    px = safe_float(getattr(entry, "mid", None) or getattr(entry, "price", None) or getattr(entry, "last", None), 0.0)
    iv = safe_float(getattr(entry, "implied_volatility", None) or getattr(entry, "iv", None), 0.0)
    return {"price": px, "iv": iv}


def evaluate_us_monitor_rules(
    db: DuckDBClient | None = None,
    *,
    quotes: Mapping[str, Any] | None = None,
    structures: Mapping[str, Any] | None = None,
    chains: Mapping[str, Any] | None = None,
    rt: RedisRuntime | None = None,
    cooldown_seconds: float = 60.0,
    publish: bool = True,
) -> list[dict[str, Any]]:
    """Evaluate active US monitor rules with cooldown dedup and optional `pgc:us:alerts` fan-out."""
    target_db = db or get_db()
    redis_rt = rt or get_redis_runtime()
    now_utc = datetime.now(UTC)

    quote_map: dict[str, dict[str, float]] = {
        str(k).strip().upper(): _extract_quote_metrics(v) for k, v in (quotes or {}).items()
    }
    for ch in (chains or {}).values():
        contracts = (
            [*ch.get("calls", []), *ch.get("puts", [])]
            if isinstance(ch, Mapping)
            else [*(getattr(ch, "calls", None) or []), *(getattr(ch, "puts", None) or [])]
        )
        for c in contracts:
            occ = str(c.get("occ_symbol") if isinstance(c, Mapping) else getattr(c, "occ_symbol", "")).strip().upper()
            if occ and occ not in quote_map:
                quote_map[occ] = _extract_quote_metrics(c)

    struct_map: dict[str, dict[str, Any]] = {
        str(k).strip().upper(): (dict(v) if isinstance(v, Mapping) else v.model_dump())
        for k, v in (structures or {}).items()
    }

    all_rows = target_db.fetchall_dicts(
        """
        SELECT rule_id, user_id, symbol, underlying_symbol, name, rule_type,
               threshold, note, last_triggered_at, created_at
        FROM monitor_rules
        WHERE market = 'US' AND enabled = TRUE
        ORDER BY user_id ASC, created_at ASC, rule_id ASC
        """,
    )
    by_user: dict[str, list[dict[str, Any]]] = {}
    for r in all_rows:
        by_user.setdefault(str(r["user_id"]), []).append(r)

    rows: list[dict[str, Any]] = []
    for uid, user_rules in by_user.items():
        ent = get_user_entitlement(target_db, uid, rt=redis_rt)
        if ent.get("is_admin_bypass"):
            rows.extend(user_rules)
        else:
            max_rules = max(0, int((ent.get("quotas") or {}).get("max_monitor_rules", 5)))
            rows.extend(user_rules[:max_rules])

    triggered: list[dict[str, Any]] = []
    for r in rows:
        last_dt = _parse_ts_utc(r.get("last_triggered_at"))
        if last_dt is not None and (now_utc - last_dt).total_seconds() < cooldown_seconds:
            continue

        sym = str(r["symbol"]).strip().upper()
        ul = str(r.get("underlying_symbol") or sym).strip().upper()
        rtype = str(r["rule_type"]).strip().upper()
        thr = safe_float(r.get("threshold"), 0.0)
        q = quote_map.get(sym) or {}
        st = struct_map.get(ul) or struct_map.get(sym) or {}

        px = safe_float(q.get("price"), 0.0)
        iv = safe_float(q.get("iv"), 0.0)
        spot = safe_float(st.get("spot_price") or st.get("spot") or (quote_map.get(ul) or {}).get("price"), 0.0)
        call_wall = safe_float(st.get("call_wall"), 0.0)
        put_wall = safe_float(st.get("put_wall"), 0.0)
        zero_gamma = safe_float(st.get("zero_gamma_flip"), 0.0)
        prev_spot = safe_float(st.get("prev_spot"), 0.0)

        hit = False
        msg = ""
        if rtype == "OPTION_PRICE_ABOVE" and px > 0.0 and px >= thr:
            hit = True
            msg = f"【权利金突破】{sym} 最新价 {px:.2f} 达到目标阈值 {thr:.2f}"
        elif rtype == "OPTION_PRICE_BELOW" and px > 0.0 and px <= thr:
            hit = True
            msg = f"【权利金回落】{sym} 最新价 {px:.2f} 跌破设定阈值 {thr:.2f}"
        elif rtype == "OPTION_IV_ABOVE" and iv > 0.0 and iv >= thr:
            hit = True
            msg = f"【隐波飙升】{sym} IV {iv:.2%} 超过设定阈值 {thr:.2%}"
        elif rtype == "OPTION_IV_BELOW" and iv > 0.0 and iv <= thr:
            hit = True
            msg = f"【隐波回落】{sym} IV {iv:.2%} 低于设定阈值 {thr:.2%}"
        elif rtype == "GEX_WALL_TOUCH" and spot > 0.0:
            wall_hit = (call_wall > 0.0 and spot >= call_wall) or (put_wall > 0.0 and spot <= put_wall)
            thr_hit = thr > 0.0 and abs(spot - thr) <= max(0.5, thr * 0.005)
            if wall_hit or thr_hit:
                hit = True
                msg = f"【伽马墙位触发】{ul} 现价 {spot:.2f} 触及关键 GEX 墙位"
        elif rtype == "ZERO_GAMMA_CROSS" and spot > 0.0:
            ref_lvl = zero_gamma if zero_gamma > 0.0 else thr
            if ref_lvl > 0.0 and (
                (prev_spot > 0.0 and (prev_spot - ref_lvl) * (spot - ref_lvl) <= 0.0)
                or abs(spot - ref_lvl) <= max(0.5, ref_lvl * 0.005)
            ):
                hit = True
                msg = f"【零伽马翻转】{ul} 现价 {spot:.2f} 穿越 Zero Gamma 关键分水岭 {ref_lvl:.2f}"

        if not hit:
            continue

        target_db.execute(
            "UPDATE monitor_rules SET last_triggered_at = ? WHERE rule_id = ?",
            [now_utc.replace(tzinfo=None), str(r["rule_id"])],
        )
        alert = {
            "rule_id": str(r["rule_id"]),
            "symbol": sym,
            "underlying_symbol": ul,
            "name": str(r.get("name") or sym),
            "rule_type": rtype,
            "threshold": thr,
            "price": px if px > 0 else spot,
            "iv": iv,
            "message": msg,
            "triggered_at": now_utc.isoformat(),
        }
        if publish:
            redis_rt.publish_event(
                {
                    "type": "rule_triggered",
                    "target_user_id": str(r["user_id"]),
                    "synthetic_ticks": False,
                    "payload": alert,
                },
                channel=US_ALERT_CHANNEL,
            )
        triggered.append(alert)
    return triggered
