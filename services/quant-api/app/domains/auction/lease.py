"""One owner per auction stage, shared by scheduled and manual jobs."""

from contextvars import ContextVar
from dataclasses import dataclass

from app.infra.redis_client import RedisRuntime

QUANT_SLOT = "FREEZE_0925_QUANT"
AI_SLOT = "FREEZE_0925_AI"


class LeaseLost(RuntimeError):
    pass


@dataclass(frozen=True)
class Lease:
    runtime: RedisRuntime
    key: str
    token: str
    ttl: int


_active = ContextVar[Lease | None]("auction_lease", default=None)


def renew_active():
    owner = _active.get()
    if owner and not owner.runtime.renew_lease(owner.key, owner.token, owner.ttl):
        raise LeaseLost


def run_leased(rt, slot, td, fn, *, reuse=False):
    key = f"pgc:auction:lock:{slot}:{td}"
    ttl = 310 if slot == AI_SLOT else 120
    parent = _active.get()
    if reuse and parent and parent.key == key and parent.runtime is rt:
        renew_active()
        return fn()
    token = rt.acquire_lease(key, ttl)
    if not token:
        return {"ok": False, "skipped": "locked", "slot": slot}
    marker = _active.set(Lease(rt, key, token, ttl))
    try:
        return fn()
    except LeaseLost:
        return {"ok": False, "reason": "lease_lost"}
    finally:
        _active.reset(marker)
        rt.release_lease(key, token)


def lock_target_day(tx, td):
    """Cross-process exclusion for actual target day, including an empty target."""
    from datetime import date

    from app.infra.oltp_store import PostgresOLTPStore

    store = getattr(tx, "oltp", tx)
    if isinstance(store, PostgresOLTPStore):
        store.execute("SELECT pg_advisory_xact_lock(69025,?)", [date.fromisoformat(td).toordinal()])
    # DuckDBClient holds its connection lock for the full transaction.
