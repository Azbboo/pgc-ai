from datetime import datetime

from app.domains.us_options.flow_evidence import normalize, snapshot_events, snapshot_update
from app.domains.us_options.flow_service import list_us_flow, record_flow_events
from app.infra.redis_client import RedisRuntime

at = datetime.fromisoformat("2026-12-01T12:02:00-05:00")


def snapshot(time, volume, **values):
    c = dict(
        occ_symbol="O:NVDA261218C00150000",
        strike=150.0,
        contract_type="call",
        expiration="2026-12-18",
        underlying="NVDA",
        last=5.5,
        bid=5.3,
        ask=5.5,
        volume=volume,
        open_interest=100,
        traded_at=time,
        quoted_at=time,
        implied_volatility=0.4,
    )
    return dict(
        as_of=time,
        spot_price=144,
        underlying="NVDA",
        expiration="2026-12-18",
        source_mode="starter_delayed",
        is_delayed=True,
        delay_minutes=15,
        calls=[{**c, **values}],
        puts=[],
    )


left = snapshot("2026-12-01T16:45:00Z", 20)
right = snapshot("2026-12-01T16:46:00Z", 140)


def test_snapshot_intervals_unrelated_expired_or_gaps():
    assert not snapshot_events(dict(left, calls=[]), right, at)
    assert not snapshot_events(dict(left, expiration="2026-12-19"), right, at)
    assert not snapshot_events(right, left, at)
    assert not snapshot_events(left, dict(right, source_mode="historical"), at)
    for stamp in ("", "2026-12-01T16:46:00", "2026-12-01T12:30:00Z", "2026-11-30T16:45:00Z"):
        assert not snapshot_events(dict(left, as_of=stamp), right, at)
    assert not snapshot_events(left, right, datetime.fromisoformat("2026-12-01T18:00:00Z"))
    assert not snapshot_events(left, snapshot(right["as_of"], 300, traded_at="", quoted_at=""), at)
    assert not snapshot_events(snapshot(left["as_of"], 20, missing_fields=["volume"]), right, at)


def test_snapshot_keeps_price_provenance_and_cannot_imply_direction():
    event = snapshot_events(left, right, at)[0]
    assert event["reference"] == "last" and event["previous_volume"] == 20
    assert event["side_sentiment"] == "NEUTRAL" and event["notional_usd"] == 66000
    assert normalize(dict(event, previous_volume=999)) is None
    assert normalize(dict(event, option_type="put")) is None
    assert normalize(dict(event, size=0)) is None
    old = snapshot(right["as_of"], 140, traded_at="2026-11-30T16:45:00Z", missing_fields=["open_interest"])
    item = normalize(snapshot_events(left, old, at)[0])
    assert item["reference"] == "mid" and item["last_price"] == 5.4
    assert item["open_interest"] is None and item["vol_oi_ratio"] is None and not item["vol_gt_oi"]


def test_feed_idempotent_separates_prints_and_snapshots():
    event = snapshot_events(left, right, at)[0]
    rt = RedisRuntime()
    assert record_flow_events(rt, [event, event]) == 1
    assert record_flow_events(rt, [event]) == 0
    assert not record_flow_events(rt, [dict(event, event_id="hist")], source_mode="historical")
    printed = dict(
        event,
        event_id="print",
        observations="prints",
        previous_volume=None,
        interval_start=None,
        source_mode="advanced_live",
        delay_minutes=0,
        reference="trade",
        aggressor="BUY_ASK",
        flow_tag="BLOCK",
        side_sentiment="BULLISH",
        is_delayed=False,
    )
    assert record_flow_events(rt, [printed], source_mode="advanced_live") == 1
    assert list_us_flow(rt=rt)["source_mode"] == "mixed"
    actual = list_us_flow(rt=rt, sentiment="BULLISH")["events"]
    assert [it["observations"] for it in actual] == ["prints"]
    assert actual[0]["previous_volume"] is None


def test_snapshots_require_identical_source_clocks_and_valid_provenance():
    for mutation in [
        {"delay_minutes": 25},
        {"delay_minutes": "bad"},
        {"is_delayed": False},
        {"source_mode": "advanced_live"},
    ]:
        assert not snapshot_events(left, {**right, **mutation}, at)
    assert not snapshot_events(left, right, datetime.fromisoformat("2026-12-01T16:45:55Z"))
    assert not snapshot_events(left, right, at.replace(tzinfo=None))
    event = snapshot_events(left, right, at)[0]
    assert normalize(dict(event, interval_start="2026-12-01T16:13:00Z")) is None
    assert normalize(dict(event, reported_at=left["as_of"])) is None
    assert normalize(dict(event, aggressor="BUY_ASK", flow_tag="BLOCK")) is None
    assert normalize(dict(event, observations="prints")) is None
    assert not record_flow_events(RedisRuntime(), [event], source_mode="advanced_live")
    assert not record_flow_events(RedisRuntime(), [dict(event, source_mode="historical")])


def test_volume_correction_and_recovery_do_not_create_paper_flow():
    prior = right
    for minute, volume in [(47, 10), (48, 90), (49, 160), (50, 270)]:
        current = snapshot(f"2026-12-01T16:{minute}:00Z", volume)
        changes, prior = snapshot_update(prior, current, at)
        assert "_volume_floor" not in current
        if minute < 50:
            assert not changes
        else:
            assert len(changes) == 1 and changes[0]["size"] == 110
            assert changes[0]["previous_volume"] == 160
            assert "_volume_floor" not in prior
