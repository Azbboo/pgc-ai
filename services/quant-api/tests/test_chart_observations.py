"""Period headers, time boundaries and incomplete price/turnover observations."""

from datetime import date, datetime
from types import SimpleNamespace

from app.domains.market import kline_service as charts
from app.domains.market import sessions
from app.domains.market.chart_history import _aggregate_daily_to_period, _enrich_ohlc_with_indicators
from app.domains.market.chart_observations import normalize_rows
from app.infra.redis_client import RedisRuntime


def test_chart_never_uses_first_open_as_previous_close_or_sums_partial_amount():
    row = dict(symbol="600519.SH", open=10, high=12, low=9, close=11, tradedate="20261201")
    days = normalize_rows([row, {**row, "tradedate": "20261202", "amount": 1e8, "close": 12}],
                          is_index=False, symbol="600519.SH", through=date(2026, 12, 2))
    first, second = _enrich_ohlc_with_indicators(days)
    assert first["prev"] == 0 and not first["turnoverKnown"]
    assert second["prev"] == 11 and second["turnoverKnown"] and second["pctChg"] == 9.09
    for period in ("week", "month"):
        [bar] = _enrich_ohlc_with_indicators(_aggregate_daily_to_period(days, period))
        assert not bar["turnoverKnown"] and bar["prev"] == 0
    days[0].update(amount_yi=0, prev_close=9)
    [bar] = _enrich_ohlc_with_indicators(_aggregate_daily_to_period(days, "week"))
    assert bar["turnoverKnown"] and bar["turnoverYi"] == 1 and bar["prev"] == 9 and bar["pctChg"] == 33.33


def test_index_observations_keep_aliases_separate_and_discard_bad_candles():
    row = dict(symbol="000001.SH", open=10, high=12, low=9, close=11)
    invalid = [
        dict(tradedate="20261201", symbol="000001.SZ"), dict(tradedate="20261202", high=9),
        dict(tradedate="20261203"), dict(tradedate="20261203", close=10), dict(tradedate="20261205"),
        dict(tradedate="20261207"), dict(tradedate="20260230"), dict(tradedate="20261001"),
    ]
    good = dict(**row, tradedate="20261204", pre_close=10)
    result = normalize_rows([good, good, *[{**row, **r} for r in invalid]], is_index=True,
                            symbol="000001.SH", through=date(2026, 12, 6))
    assert [r["iso"] for r in result] == ["2026-12-04"]


def test_auction_and_close_do_not_reuse_previous_session_cache(monkeypatch):
    now = datetime(2026, 12, 7, 8, tzinfo=sessions.CN)
    runtime = RedisRuntime()
    calls = []

    def load(*args, **kwargs):
        calls.append(now.time())
        return [{"iso": "2026-12-04" if len(calls) < 3 else "2026-12-07"}]

    monkeypatch.setattr(charts, "_cst_now", lambda: now)
    monkeypatch.setattr(charts, "get_redis_runtime", lambda _: runtime)
    monkeypatch.setattr(charts, "_fetch_real_meoz_kline_uncached", load)

    def read():
        return charts._fetch_real_meoz_kline(
            "600519.SH", "day", 240, SimpleNamespace(has_meoz_api_key=lambda: True), force_refresh=False
        )

    assert read()["is_closed_final"] and read()["is_current"] and len(calls) == 1
    now = now.replace(hour=9, minute=15)
    assert not read()["is_current"] and not read()["is_closed_final"] and len(calls) == 2
    now = now.replace(hour=15, minute=5)
    assert read()["is_closed_final"] and read()["is_current"] and len(calls) == 3
    now = now.replace(day=8, hour=10)
    assert not read()["is_current"] and len(calls) == 4
    now = now.replace(month=10, day=1)
    assert charts._ashare_session_meta() == (False, True, "2026-10-01")
