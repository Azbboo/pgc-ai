"""Single-key auction snapshots. The time of the AI revision is distinct from the freeze."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from typing import Any

from app.config import Settings
from app.infra.redis_client import get_redis_runtime
from app.infra.redis_keys import auction_frozen_matrix_key
from app.utils.auction_observations import value_of

from .case_evidence import case_digest
from .scorer_version import RULES
from .time_rules import created_at_call, frozen_at_call

QUANT = "量化规则视图"
AI_MODES = ("大模型双通道", "大模型单通道降级")
_STATUSES = {"pending", "ready", "degraded", "quant_only"}


def format_ai_status_label(ai_status: str, engine_mode: str = "") -> str:
    return {
        "pending": "量化秒出 · AI 评分中",
        "ready": "AI 单通道已就绪" if "单通道" in engine_mode else "AI 双通道已就绪",
        "degraded": "AI 通道受限 · 量化定格",
        "quant_only": "量化规则定格",
        "historical": "历史复核",
        "recomputed": "实时量化复算 · 未定格",
    }.get(ai_status, "")


def matrix_engine(candidates: list[dict]) -> str:
    modes = {row.get("engine_mode") for row in candidates}
    return next((mode for mode in AI_MODES if mode in modes), QUANT)


def auction_context(rows: list[dict]) -> dict:
    """Only matched auctions enter the quote comparison or the warning lists."""

    def warnings(pool: list[dict]) -> list[dict]:
        return [
            {
                "symbol": r["symbol"],
                "name": r.get("name") or r["symbol"],
                "auc_pct_chg": round(float(r["auc_pct_chg"]), 2),
                "auc_amt_yi": round(float(r["auc_amt"]) / 1e8, 2),
            }
            for r in pool[:8]
        ]

    return {
        "matched_auctions": {str(r["symbol"]).upper(): float(r["auc_pct_chg"]) for r in rows},
        "nuclear_warnings": warnings(
            sorted((r for r in rows if r.get("kp_nuke_flag")), key=lambda r: r["auc_pct_chg"])
        ),
        "overheat_warnings": warnings(
            sorted((r for r in rows if r["auc_pct_chg"] >= 6), key=lambda r: -r["auc_amt"])
        ),
    }


def _utc(value: str) -> datetime:
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        raise ValueError("missing offset")
    return stamp.astimezone(UTC)


def visible_at(payload: dict, at: datetime) -> bool:
    if payload.get("ai_status") == "ready" and not payload.get("ai_updated_at_utc"):
        return False
    recorded = _utc(payload["recorded_at_utc"])
    revision = _utc(payload.get("ai_updated_at_utc") or payload["recorded_at_utc"])
    td = payload.get("trade_date")
    if isinstance(td, str) and td and not created_at_call(td, recorded, at):
        return False
    return recorded <= revision <= at.astimezone(UTC)


def _finite(value):
    return type(value) in (int, float) and value_of(value) is not None


def _finite_tree(value):
    # JSON decoders may accept non-standard constants and overflow 1e999 to infinity.
    if isinstance(value, dict):
        return all(_finite_tree(v) for v in value.values())
    if isinstance(value, (list, tuple)):
        return all(_finite_tree(v) for v in value)
    return type(value) not in (int, float) or _finite(value)


def _strings(value):
    return isinstance(value, list) and all(isinstance(v, str) for v in value)


def _has_name(item):
    return isinstance(item.get("name"), str) and bool(item["name"].strip())


def _valid_candidate(item):
    if not _has_name(item) or not isinstance(item["symbol"], str) or not _strings(item.get("strategy_tags")):
        return False
    for field in ("strategy_labels", "veto_reasons"):
        if field in item and not _strings(item[field]):
            return False
    for field in ("sector_score", "peer_rank"):
        if type(item.get(field)) is not int:
            return False
    for field in ("brief", "trace_payload"):
        if field in item and not isinstance(item[field], dict):
            return False
    for field in ("gate_passed", "dual_veto", "chg_risk_flag", "tail_hard_block", "late_smash_zt"):
        if field in item and type(item[field]) is not bool:
            return False
    for field in (
        "code",
        "sector_name",
        "verdict_tier",
        "engine_mode",
        "hunter_grade",
        "seal_state",
        "tail_pattern",
        "tail_label",
        "tail_summary",
        "tail_warning",
        "sector_strength_grade",
    ):
        if field in item and not isinstance(item[field], str):
            return False
    for field in (
        "open_bid_pct",
        "tail_60s_chg",
        "drop_from_0920_peak",
        "pct_0920",
        "pct_0924",
        "pct_0925",
        "cur_price",
        "cur_pct_chg",
        "after_auc_pct",
        "high_from_auc_pct",
        "low_from_auc_pct",
        "t1_close_pct",
    ):
        if item.get(field) is not None and not _finite(item[field]):
            return False
    required = (
        "m_price",
        "auc_pct_chg",
        "hunter_score",
        "dual_ai_prob",
        "dual_ai_raw",
        "pro_score",
        "k3_risk",
        "auc_amt_yi",
        "auc_vol_ratio",
        "auc_to_pre_vol_pct",
    )
    if item.get("scorer_version") == "v6" and item.get("verdict_tier") == "LOCKED_LIMIT":
        required = tuple(k for k in required if k not in ("auc_vol_ratio", "auc_to_pre_vol_pct"))
    return all(_finite(item.get(k)) for k in required) and (
        "auc_net_wan" not in item or _finite(item["auc_net_wan"])
    )


def _valid(td: str, data: Any) -> bool:
    if not isinstance(data, dict) or data.get("trade_date") != td or data.get("is_frozen") is not True:
        return False
    if data.get("ai_status") not in _STATUSES or data.get("engine_mode") not in (*AI_MODES, QUANT):
        return False
    if not isinstance(data.get("emotion"), dict) or not (data.get("candidates") or data.get("themes") or data.get("bellwethers")):
        return False
    for field in ("candidates", "themes", "bellwethers", "nuclear_warnings", "overheat_warnings"):
        rows = data.get(field)
        if not isinstance(rows, list) or not all(
            isinstance(r, dict)
            and ((r.get("theme_name") or r.get("theme_code")) if field == "themes" else r.get("symbol"))
            for r in rows
        ):
            return False
    if not _finite_tree(data) or not all(
        _valid_candidate(c) for c in data["candidates"] + data["bellwethers"]
    ):
        return False
    if not all(_has_name(w) for w in data["nuclear_warnings"] + data["overheat_warnings"]):
        return False
    fields = {
        "themes": ("stock_count", "strong_cnt", "avg_chg", "avg_vr", "auc_net", "sector_score"),
        "nuclear_warnings": ("auc_pct_chg", "auc_amt_yi"),
        "overheat_warnings": ("auc_pct_chg", "auc_amt_yi"),
    }
    for key, required in fields.items():
        if any(not _finite(row.get(name)) for row in data[key] for name in required):
            return False
    members = data.get("theme_members", [])
    if not isinstance(members, list) or not all(
        isinstance(r, dict)
        and all(isinstance(r.get(k), str) and r[k].strip() for k in ("symbol", "theme_code", "theme_name"))
        for r in members
    ):
        return False
    matched = data.get("matched_auctions")
    if not isinstance(matched, dict) or any(not _finite(v) for v in matched.values()):
        return False
    if data["ai_status"] == "ready" and not data.get("ai_updated_at_utc"):
        return False
    recorded = _utc(data["recorded_at_utc"])
    revision = _utc(data.get("ai_updated_at_utc") or data["recorded_at_utc"])
    return created_at_call(td, recorded, revision) and (
        data["ai_status"] != "ready" or frozen_at_call(td, revision, revision)
    )


def _encode_date(value: Any) -> str:
    if isinstance(value, date):
        return value.isoformat()
    raise TypeError("unsupported snapshot value")


def _seal(data, *, writing):
    version = data.get("scorer_version", "v5") if writing else data["scorer_version"]
    rules = RULES[version]
    rows = data["candidates"] + data["bellwethers"]
    symbols = [r["symbol"] for r in rows]
    if len(set(symbols)) != len(symbols) or any(r.get("scorer_version", "v5") != version for r in rows):
        return False
    if version == "v6":
        batch = data["batch_id"]
        if not rows or any(r.get("_batch_id") != batch for r in rows):
            return False
        if any(r.get("main_pool_rank") != i or r.get("is_observation") is not False
               for i, r in enumerate(data["candidates"], 1)):
            return False
    else:
        batch = case_digest([data["trade_date"], data["recorded_at_utc"], symbols])
    expected = dict(scorer_version=version, rules_version=rules, batch_id=batch, ordered_symbols=symbols)
    if any(data.get(k, v) != v for k, v in expected.items()):
        return False
    if writing:
        data.update(expected)
    elif not expected.keys() <= data.keys():
        return False
    signed = {k: v for k, v in data.items() if k != "revision"}
    if version == "v5":
        # Legacy hot examples are checked against the trace at scoring time.
        # A mismatch must degrade that batch, never silently recover and score.
        signed["candidates"] = [{k: v for k, v in c.items() if k != "similar_cases"} for c in data["candidates"]]
    revision = case_digest(signed)
    if writing:
        data["revision"] = revision
    return data.get("revision") == revision


def save_hot_auction_matrix(
    cfg: Settings, trade_date: str, payload: dict, *, ttl_seconds: int = 36 * 3600
) -> bool:
    td = trade_date.strip()
    try:
        data = {
            "trade_date": td,
            "emotion": {},
            "candidates": [],
            "themes": [],
            "bellwethers": [],
            "nuclear_warnings": [],
            "overheat_warnings": [],
            "matched_auctions": {},
            "theme_members": [],
            "ai_updated_at_utc": None,
            "engine_mode": QUANT,
            **payload,
        }
        if not _valid(td, data):
            return False
        data["ai_status_label"] = format_ai_status_label(data["ai_status"], data["engine_mode"])
        clean = json.loads(json.dumps(data, default=_encode_date, ensure_ascii=False, allow_nan=False))
        if not _seal(clean, writing=True):
            return False
        return get_redis_runtime(cfg).set_json(
            auction_frozen_matrix_key(td), clean, ttl_seconds=ttl_seconds, shared=True
        )
    except Exception:
        return False


def load_hot_auction_matrix(cfg: Settings, trade_date: str) -> dict[str, Any] | None:
    td = trade_date.strip()
    try:
        rt = get_redis_runtime(cfg)
        data = rt.get_json(auction_frozen_matrix_key(td))
        if data is None:
            data = rt.get_json(f"pgc:auction:frozen_matrix:v1:{td}")
            if not _valid(td, data) or data.get("scorer_version", "v5") != "v5":
                return None
            data.update(scorer_version="v5", rules_version=RULES["v5"])
        elif not _valid(td, data) or not _seal(data, writing=False):
            return None
        data["matched_auctions"] = {s: float(p) for s, p in data["matched_auctions"].items()}
        data["ai_status_label"] = format_ai_status_label(data["ai_status"], data["engine_mode"])
        return data
    except Exception:
        return None
