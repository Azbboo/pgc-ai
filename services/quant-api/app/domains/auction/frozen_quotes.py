"""Use only a trace belonging to the visible candidate revision for original quotes."""

from datetime import UTC

from app.utils.auction_observations import has_match, value_of

from .case_evidence import decode_routing
from .time_rules import frozen_row_at_call

LOCKED_DISPLAY = {
    "engine_mode": "一字封单风向标",
    "pro_thesis": "竞价已封死一字板，仅作板块高度风向标。",
    "risk_reason": "一字封死买不进，不占可买候选名额",
}


def _utc(stamp):
    return stamp.astimezone(UTC).replace(tzinfo=None) if stamp.tzinfo else stamp


def frozen_quote(td, at, row, trace):
    if not trace or not frozen_row_at_call(td, row["created_at"], row["updated_at"], at):
        return None
    stamp = trace.get("created_at")
    if not stamp or not _utc(row["created_at"]) <= _utc(stamp) <= _utc(row["updated_at"]):
        return None
    symbol = row["symbol"].upper()
    routing = decode_routing(trace.get("model_routing_json")) or {}
    raw = routing.get("frozen_match")
    if not isinstance(raw, dict) or not has_match(raw):
        return None
    if raw.get("symbol", symbol) != symbol or raw.get("trade_date", td) != td:
        return None
    brief = decode_routing(trace.get("briefs_json"))
    if brief is None or brief.get("symbol", symbol) != symbol or brief.get("trade_date", td) != td:
        return None
    metrics = brief.get("auction_metrics", {})
    if not isinstance(metrics, dict):
        return None
    quote = {}
    for field in (
        "m_price",
        "auc_pct_chg",
        "auc_vol",
        "auc_amt",
        "auc_vol_ratio",
        "auc_to_pre_vol_pct",
        "open_bid_pct",
        "auc_net",
    ):
        value = value_of(raw.get(field))
        if field in metrics:
            stated = value_of(metrics[field])
            if stated is None or (value is not None and round(stated, 2) != round(value, 2)):
                return None
            if value is None:
                value = stated
        if value is not None:
            quote[field] = value
    return dict(quote, symbol=symbol, name=row.get("name"), kp_nuke_flag=raw.get("kp_nuke_flag") is True)
