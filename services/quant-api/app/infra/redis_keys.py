"""Redis key builders and Pub/Sub channel constants for PGC-AI."""

from __future__ import annotations

INTRADAY_EVENTS_CHANNEL = "pgc:intraday:events"
CONTROL_EVENTS_CHANNEL = "pgc:control:events"
WORKER_COMMANDS_CHANNEL = "pgc:worker:commands"
WORKER_COMMAND_QUEUE_KEY = "pgc:worker:cmd_queue"

US_TICK_CHANNEL = "pgc:us:ticks"
US_FLOW_CHANNEL = "pgc:us:flow"
US_ALERT_CHANNEL = "pgc:us:alerts"
US_ALL_CHANNELS: tuple[str, ...] = (US_TICK_CHANNEL, US_FLOW_CHANNEL, US_ALERT_CHANNEL)

PRESENCE_ONLINE_KEY = "pgc:presence:online"
BARRAGE_EVENTS_CHANNEL = "pgc:barrage:events"
BARRAGE_ONLINE_KEY = "pgc:barrage:online"


def barrage_cooldown_key(user_id: str) -> str:
    return f"pgc:barrage:cd:{user_id}"


def barrage_minute_rate_key(user_id: str) -> str:
    return f"pgc:barrage:rate:{user_id}"


def barrage_dup_key(user_id: str) -> str:
    return f"pgc:barrage:dup:{user_id}"


def us_quote_key(symbol: str) -> str:
    return f"pgc:us:quote:{symbol.strip().upper()}"


def us_chain_key(underlying: str, expiration: str) -> str:
    return f"pgc:us:chain:{underlying.strip().upper()}:{expiration.strip()}"


def us_structure_key(underlying: str) -> str:
    return f"pgc:us:structure:{underlying.strip().upper()}"


def us_flow_recent_key() -> str:
    return "pgc:us:flow:recent"


def us_sf_key(key: str) -> str:
    clean = key.strip()
    if clean.startswith("pgc:us:sf:"):
        return clean
    clean = clean.removeprefix("pgc:us:").lstrip(":")
    return f"pgc:us:sf:{clean}"


def user_auth_cache_key(user_id: str) -> str:
    return f"pgc:user:auth:{user_id}"


def revoked_sid_key(session_id: str) -> str:
    return f"pgc:revoked_sid:{session_id}"


def session_token_version_key(session_id: str) -> str:
    return f"pgc:session:ver:{session_id}"


def entitlement_cache_key(user_id: str) -> str:
    return f"pgc:entitlement:{user_id}"


def llm_hour_quota_key(user_id: str) -> str:
    return f"pgc:quota:llm:hour:{user_id}"


def llm_day_quota_key(user_id: str) -> str:
    return f"pgc:quota:llm:day:{user_id}"


def llm_guest_quota_key(client_ip: str) -> str:
    clean_ip = client_ip.strip() or "unknown"
    return f"pgc:quota:llm:guest:{clean_ip}"


def ai_budget_cost_day_key(day_iso: str) -> str:
    return f"pgc:ai:budget:cost_milli:{day_iso.strip()}"


def ai_budget_tokens_day_key(day_iso: str) -> str:
    return f"pgc:ai:budget:tokens:{day_iso.strip()}"


def ai_fallback_spam_key(identity: str) -> str:
    clean_id = identity.strip() or "unknown"
    return f"pgc:ratelimit:ai_fallback:{clean_id}"


def login_ratelimit_key(ip: str, username: str) -> str:
    clean_ip = ip.strip() or "unknown"
    clean_user = username.strip().lower() or "anonymous"
    return f"pgc:ratelimit:login:{clean_ip}:{clean_user}"


def login_user_ratelimit_key(username: str) -> str:
    clean_user = username.strip().lower() or "anonymous"
    return f"pgc:ratelimit:login:user:{clean_user}"


def agent_job_lock_key(slot_kind: str, trade_date: str) -> str:
    return f"pgc:agent:lock:{slot_kind.strip().lower()}:{trade_date.strip()}"


def agent_latest_brief_key(market: str = "CN_A") -> str:
    return f"pgc:agent:latest:{market.strip().upper()}"


def agent_atlas_overlay_key(trade_date: str) -> str:
    return f"pgc:agent:atlas_overlays:{trade_date.strip()}"


def agent_source_cb_key(source_name: str) -> str:
    return f"pgc:agent:source_cb:{source_name.strip().lower()}"


def agent_sentinel_debounce_key(symbol: str, event_kind: str) -> str:
    return f"pgc:agent:sentinel_debounce:{symbol.strip().upper()}:{event_kind.strip().lower()}"


def auction_frozen_matrix_key(trade_date: str) -> str:
    return f"pgc:auction:frozen_matrix:v1:{trade_date.strip()}"
