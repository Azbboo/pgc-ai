"""Notify auction readers only after the snapshot is atomically visible."""

from app.domains.auction.lease import renew_active
from app.domains.auction.time_rules import now_cn
from app.infra.redis_keys import INTRADAY_EVENTS_CHANNEL


def publish_auction_snapshot(db, path, runtime, trade_date, slot, *, publisher) -> bool:
    renew_active()
    if publisher(db, path) is not True:
        return False
    renew_active()
    if trade_date:
        runtime.publish_event(
            {
                "type": "auction_snapshot_ready",
                "trade_date": trade_date,
                "slot": slot,
                "ts": now_cn().isoformat(),
            },
            channel=INTRADAY_EVENTS_CHANNEL,
        )
    return True
