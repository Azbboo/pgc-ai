"""Reserve Redis capacity under a durable, per-session OLTP row lock."""

import json
import logging
import re
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from worker.config import ensure_quant_api_importable

ensure_quant_api_importable()

from app.domains.barrage.strategy_signals import STRATEGY_SIGNAL_USER_ID, _signal_id  # noqa: E402
from app.domains.market.sessions import CN  # noqa: E402

logger = logging.getLogger(__name__)
TTL = 100800
LIMIT = 3

# The session row serializes writers even if Redis evicts every key mid-transaction.
# Pending owners expire quickly. A previous owner cannot refund a newer reservation.
_RESERVE = """
local used = tonumber(ARGV[2])
local prior = redis.call('GET',KEYS[2])
if prior and prior ~= ARGV[2] then return 0 end
if used >= tonumber(ARGV[3]) or ARGV[5] == 'blocked' then
    redis.call('SET',KEYS[2],used,'EX',ARGV[4])
    return 0
end
if redis.call('SET',KEYS[1],ARGV[1],'NX','EX',60) then
    redis.call('SET',KEYS[3],ARGV[1],'EX',60)
    redis.call('SET',KEYS[2],used+1,'EX',ARGV[4])
    return 1
end
return 0
"""

_FINISH = """
if redis.call('GET',KEYS[1]) ~= ARGV[1] then return 0 end
if ARGV[2] == 'commit' then
    redis.call('EXPIRE',KEYS[1],ARGV[4])
else
    redis.call('DEL',KEYS[1])
    if redis.call('GET',KEYS[3]) == ARGV[1] and tonumber(redis.call('GET',KEYS[2])) == tonumber(ARGV[3])+1 then
        redis.call('SET',KEYS[2],ARGV[3],'EX',ARGV[4])
    end
end
return 1
"""


class _NoDelivery(Exception):
    pass


def _validate_slots(sent):
    if not isinstance(sent, list) or len(sent) > LIMIT:
        raise ValueError("Invalid session receipts")
    seen = set()
    for slot in sent:
        if not isinstance(slot, str) or not re.fullmatch(r"[\w.-]+(?::[\w.-]+)*:(?:first|upgrade)", slot):
            raise ValueError("Invalid receipt identity")
        code, phase = slot.rsplit(":", 1)
        if slot in seen or (phase == "upgrade" and code + ":first" not in seen):
            raise ValueError("Invalid receipt order")
        seen.add(slot)


def _verify_messages(tx, day, sent):
    """Require the same set of direction/phase identities across all delivered channels."""
    start = datetime.fromisoformat(day).replace(tzinfo=CN).astimezone(UTC).replace(tzinfo=None)
    end = start + timedelta(days=1)
    actual = set()
    for (payload,) in tx.fetchall_tuples(
        """SELECT DISTINCT payload FROM user_alert_history WHERE market='CN_A' AND symbol=''
           AND first_at>=? AND first_at<?""", [start, end],
    ):
        item = json.loads(payload)
        if item.get("source") == "ignition":
            phase = "first" if item["phase"] == "latent_confirm" else item["phase"]
            slot = f"{item['sector']}:{phase}"
            if item["day"] != day or item["subject"] != slot:
                raise ValueError("Inconsistent inbox evidence")
            actual.add(slot)

    # Resolve the irreversible public IDs only against the locked receipt set.
    # Any extra message (including one with a missing ledger) fails closed.
    expected = {_signal_id(day, *slot.rsplit(":", 1)): slot for slot in sent}
    for (mid,) in tx.fetchall_tuples(
        """SELECT message_id FROM barrage_messages WHERE channel='CN_A' AND user_id=?
           AND stance='SIGNAL' AND symbol='' AND created_at>=? AND created_at<?""",
        [STRATEGY_SIGNAL_USER_ID, start, end],
    ):
        if mid not in expected:
            raise ValueError("Unverified public delivery")
        actual.add(expected[mid])
    if actual != set(sent):
        raise ValueError("Session receipts do not match delivered messages")


def _lock_day(tx, key):
    # The no-op upsert takes the PostgreSQL row lock. DuckDB serializes oltp_transaction locally.
    row = tx.execute_returning_one(
        """INSERT INTO platform_settings(setting_key,value_json) VALUES (?, '[]')
           ON CONFLICT(setting_key) DO UPDATE SET value_json=platform_settings.value_json
           RETURNING value_json""",
        [key],
    )
    sent = json.loads(row["value_json"])
    _validate_slots(sent)
    return sent


def deliver_once(db, rt, day, code, phase, deliver):
    """Commit only durable inbox or public message inserts. No process-local fallback."""
    key = f"ignition:{day}"
    slot = code + (":upgrade" if phase == "upgrade" else ":first")
    keys = (f"pgc:{key}:{slot}", f"pgc:{key}:daily_count", f"pgc:{key}:pending")
    token = uuid4().hex
    attempted = committed = False
    try:
        with db.oltp_transaction() as tx:
            sent = _lock_day(tx, key)
            _verify_messages(tx, day, sent)
            blocked = slot in sent or (phase == "upgrade" and code + ":first" not in sent)
            attempted = True
            allowed = rt.eval_shared(_RESERVE, keys, (token, len(sent), LIMIT, TTL, "blocked" if blocked else ""))
            if allowed != 1:
                attempted = False
                return False
            if not deliver(tx):
                raise _NoDelivery
            next_slots = [*sent, slot]
            _validate_slots(next_slots)
            _verify_messages(tx, day, next_slots)
            saved = tx.execute_returning_one(
                """UPDATE platform_settings SET value_json=?, updated_at=CURRENT_TIMESTAMP
                   WHERE setting_key=? RETURNING setting_key""",
                [json.dumps(next_slots), key],
            )
            if not saved:
                raise _NoDelivery
        committed = True
    except _NoDelivery:
        pass
    except Exception:
        logger.warning("Cannot verify ignition delivery for %s", day)
    finally:
        if attempted:
            try:
                rt.eval_shared(_FINISH, keys, (token, "commit" if committed else "rollback", len(sent), TTL))
            except Exception:
                logger.warning("Ignition reservation settlement unavailable for %s", day)
    return committed
