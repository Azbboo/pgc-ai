"""M1 Tests: USMarketAdapter, MassiveAdapter (Starter/Advanced dual-mode, fixtures, zero key leak) & Lifespan."""

from __future__ import annotations

import asyncio
import json
import math
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.connectors.us_market import (
    MassiveAdapter,
    MassiveError,
    MassiveUnauthorizedError,
    close_shared_massive_adapter,
    get_massive_adapter,
)
from app.main import create_app
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton
from app.storage.us_duckdb_client import reset_us_duckdb_singleton

FIXTURES_DIR = (
    Path(__file__).resolve().parents[1] / "app" / "connectors" / "us_market" / "fixtures"
)


def _load_fixture(name: str):
    return json.loads((FIXTURES_DIR / name).read_text(encoding="utf-8"))


def _make_settings(
    tmp_path: Path,
    *,
    api_key: str | None = "MASSIVE_SECRET_TEST_XYZ",
    tier: str = "auto",
) -> Settings:
    return Settings(
        MASSIVE_API_KEY=SecretStr(api_key) if api_key else None,
        MASSIVE_TIER=tier,  # type: ignore[arg-type]
        DUCKDB_PATH=str(tmp_path / "cn.duckdb"),
        US_DUCKDB_PATH=str(tmp_path / "us.duckdb"),
        US_PARQUET_DIR=str(tmp_path / "us_parquet"),
    )


def test_massive_adapter_starter_fixtures_and_chain_edge_cases(tmp_path: Path) -> None:
    quote_fx = _load_fixture("starter_quote_NVDA.json")
    bars_fx = _load_fixture("starter_bars_NVDA_day.json")
    contracts_fx = _load_fixture("starter_contracts_NVDA.json")
    chain_fx = _load_fixture("starter_chain_NVDA.json")

    def handler(req: httpx.Request) -> httpx.Response:
        assert req.headers.get("Authorization") == "Bearer MASSIVE_SECRET_TEST_XYZ"
        path = req.url.path
        if path.endswith("/v2/snapshot/locale/us/markets/stocks/tickers/NVDA"):
            return httpx.Response(200, json=quote_fx)
        if "/v2/aggs/ticker/NVDA/range/" in path:
            return httpx.Response(200, json=bars_fx)
        if path.endswith("/v3/reference/options/contracts"):
            return httpx.Response(200, json=contracts_fx)
        if path.endswith("/v3/snapshot/options/NVDA"):
            return httpx.Response(200, json=chain_fx)
        return httpx.Response(404)

    adapter = MassiveAdapter(
        settings=_make_settings(tmp_path, tier="starter"),
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    q = adapter.get_underlying_quote("nvda")
    assert q.symbol == "NVDA"
    assert q.price == pytest.approx(143.8)
    assert q.is_delayed is True
    assert q.delay_minutes == 15
    assert q.source_mode == "starter_delayed"

    bars = adapter.get_underlying_bars("NVDA", period="day", limit=10)
    assert len(bars) == 3
    assert bars[-1].close == pytest.approx(143.8)

    exps = adapter.get_option_expirations("NVDA")
    assert [e.expiration for e in exps] == ["2026-12-04", "2026-12-18"]
    assert exps[1].is_monthly is True  # 2026-12-18 is 3rd Friday of Dec 2026
    assert exps[1].contract_count == 3

    chain = adapter.get_option_chain("NVDA", "2026-12-18")
    assert chain.spot_price == pytest.approx(143.8)
    assert chain.is_delayed is True
    assert chain.delay_minutes == 15
    assert len(chain.calls) == 2
    assert len(chain.puts) == 2

    # Edge case 1: zero OI and missing greeks/IV
    c_150 = next(c for c in chain.calls if c.strike == 150.0)
    assert c_150.open_interest == 0
    assert c_150.implied_volatility is None
    assert c_150.delta is None
    assert c_150.mid == pytest.approx(3.1)

    # Edge case 2: zero bid/ask falls back to last/close cleanly with no NaN
    p_150 = next(p for p in chain.puts if p.strike == 150.0)
    assert p_150.mid == pytest.approx(8.95)
    assert math.isfinite(p_150.mid)


def test_massive_adapter_error_matrix_403_fallback_and_secret_redaction(tmp_path: Path) -> None:
    secret = "MASSIVE_SECRET_TEST_XYZ"

    # 1. Missing key -> immediate MassiveUnauthorizedError without network hit
    no_key_adapter = MassiveAdapter(
        settings=_make_settings(tmp_path, api_key=None),
        http_client=httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200))),
    )
    with pytest.raises(MassiveUnauthorizedError):
        no_key_adapter.get_underlying_quote("NVDA")

    # 2. 401 circuit breaker -> second call skips network
    hits_401 = {"n": 0}

    def h401(_req: httpx.Request) -> httpx.Response:
        hits_401["n"] += 1
        return httpx.Response(401)

    ad401 = MassiveAdapter(
        settings=_make_settings(tmp_path),
        http_client=httpx.Client(transport=httpx.MockTransport(h401)),
    )
    with pytest.raises(MassiveUnauthorizedError) as exc401:
        ad401.get_underlying_quote("NVDA")
    with pytest.raises(MassiveUnauthorizedError):
        ad401.get_underlying_quote("NVDA")
    assert hits_401["n"] == 1
    assert secret not in str(exc401.value)
    assert secret not in str(ad401.status_summary())

    # 3. Quote snapshot 403 -> automatic downgrade & prev-day aggs fallback
    def h403_quote(req: httpx.Request) -> httpx.Response:
        if "/v2/snapshot/" in req.url.path:
            return httpx.Response(403, json={"message": f"denied {secret}"})
        return httpx.Response(
            200,
            json={"results": [{"o": 500.0, "c": 505.0, "v": 1000000, "t": 1764604800000}]},
        )

    ad403 = MassiveAdapter(
        settings=_make_settings(tmp_path, tier="advanced"),
        http_client=httpx.Client(transport=httpx.MockTransport(h403_quote)),
    )
    q_fb = ad403.get_underlying_quote("SPY")
    assert q_fb.price == pytest.approx(505.0)
    assert q_fb.is_delayed is True
    assert q_fb.source_mode == "starter_delayed"
    assert ad403.effective_source_mode == "starter_delayed"

    # 4. 429 Retry-After cap at 30s
    sleeps_429: list[float] = []
    attempts_429 = {"n": 0}

    def h429(_req: httpx.Request) -> httpx.Response:
        attempts_429["n"] += 1
        if attempts_429["n"] == 1:
            return httpx.Response(429, headers={"Retry-After": "120"})
        return httpx.Response(200, json=_load_fixture("starter_quote_NVDA.json"))

    ad429 = MassiveAdapter(
        settings=_make_settings(tmp_path),
        http_client=httpx.Client(transport=httpx.MockTransport(h429)),
        sleep_fn=sleeps_429.append,
    )
    assert ad429.get_underlying_quote("NVDA").price == pytest.approx(143.8)
    assert sleeps_429 == [30.0]

    # 5. 5xx [1, 3, 7] exponential backoff
    sleeps_5xx: list[float] = []
    ad5xx = MassiveAdapter(
        settings=_make_settings(tmp_path),
        http_client=httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(503))),
        sleep_fn=sleeps_5xx.append,
    )
    with pytest.raises(MassiveError) as exc5xx:
        ad5xx.get_underlying_quote("NVDA")
    assert sleeps_5xx == [1.0, 3.0, 7.0]
    assert secret not in str(exc5xx.value)


def test_massive_adapter_advanced_ws_and_entitlement_downgrade(tmp_path: Path) -> None:
    opra_frames = _load_fixture("advanced_opra_events.json")

    class _FakeWS:
        def __init__(self, frames: list[dict]) -> None:
            self._frames = [json.dumps(f) for f in frames]
            self.sent: list[str] = []

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def send(self, msg: str) -> None:
            self.sent.append(msg)

        async def recv(self) -> str:
            if not self._frames:
                raise EOFError("done")
            return self._frames.pop(0)

    # 1. Advanced live WS yields option_trade and option_quote
    ad_live = MassiveAdapter(
        settings=_make_settings(tmp_path, tier="auto"),
        http_client=httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200))),
        ws_connect_fn=lambda _url: _FakeWS(opra_frames),
    )

    async def _collect(ad: MassiveAdapter):
        out = []
        async for ev in ad.stream_live_events(["O:NVDA261218C00150000"]):
            out.append(ev)
        return out

    events = asyncio.run(_collect(ad_live))
    assert len(events) == 2
    assert events[0].event_type == "option_trade"
    assert events[0].underlying == "NVDA"
    assert events[0].is_delayed is False
    assert events[1].event_type == "option_quote"
    assert events[1].bid == pytest.approx(3.10)
    assert events[1].ask == pytest.approx(3.15)
    assert ad_live.effective_source_mode == "advanced_live"

    # 2. WS auth_failed cleanly downgrades to starter_delayed with zero fabricated events
    auth_fail_frames = [{"ev": "status", "status": "auth_failed", "message": "not authorized"}]
    ad_downgrade = MassiveAdapter(
        settings=_make_settings(tmp_path, tier="advanced"),
        http_client=httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200))),
        ws_connect_fn=lambda _url: _FakeWS(auth_fail_frames),
    )
    events_fail = asyncio.run(_collect(ad_downgrade))
    assert events_fail == []
    assert ad_downgrade.effective_source_mode == "starter_delayed"
    assert ad_downgrade.is_delayed is True
    assert ad_downgrade.delay_minutes == 15

    # 3. List-wrapped Polygon/Massive WS handshake: connected -> auth_success -> option_trade
    list_wrapped_frames = [
        [{"ev": "status", "status": "connected", "message": "Connected Successfully"}],
        [{"ev": "status", "status": "auth_success", "message": "authenticated"}],
        [{"ev": "T", "sym": "O:NVDA261218C00150000", "p": 3.25, "s": 100, "x": 302, "t": 1764604806000}],
    ]
    ad_list = MassiveAdapter(
        settings=_make_settings(tmp_path, tier="auto"),
        http_client=httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200))),
        ws_connect_fn=lambda _url: _FakeWS(list_wrapped_frames),  # type: ignore[arg-type]
    )
    events_list = asyncio.run(_collect(ad_list))
    assert len(events_list) == 1
    assert events_list[0].price == pytest.approx(3.25)
    assert ad_list.effective_source_mode == "advanced_live"

    # 4. Exhausted status frames without auth_success downgrades cleanly
    exhausted_frames = [[{"ev": "status", "status": "connected"}] for _ in range(5)]
    ad_exhausted = MassiveAdapter(
        settings=_make_settings(tmp_path, tier="advanced"),
        http_client=httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200))),
        ws_connect_fn=lambda _url: _FakeWS(exhausted_frames),  # type: ignore[arg-type]
    )
    assert asyncio.run(_collect(ad_exhausted)) == []
    assert ad_exhausted.effective_source_mode == "starter_delayed"


def test_massive_adapter_http_error_nan_fallback_and_pool_key_hygiene(tmp_path: Path) -> None:
    secret = "MASSIVE_SECRET_TEST_XYZ"

    # 1. RemoteProtocolError / WriteTimeout wrapped as redacted MassiveError without leaking secret
    def raise_remote_err(req: httpx.Request) -> httpx.Response:
        raise httpx.RemoteProtocolError(f"protocol failure with {secret}", request=req)

    ad_err = MassiveAdapter(
        settings=_make_settings(tmp_path, api_key=secret),
        http_client=httpx.Client(transport=httpx.MockTransport(raise_remote_err)),
    )
    with pytest.raises(MassiveError) as exc_info:
        ad_err.get_underlying_quote("NVDA")
    assert secret not in str(exc_info.value)
    assert exc_info.value.__cause__ is None

    # 2. "NaN" string in lastTrade.p falls back cleanly to day.c (not treated as truthy)
    nan_quote_payload = {
        "status": "OK",
        "ticker": {
            "ticker": "NVDA",
            "day": {"c": 142.5, "v": 100000},
            "prevDay": {"c": 140.0},
            "lastTrade": {"p": "NaN", "t": 1764604800000},
            "lastQuote": {"p": 142.4, "P": 142.6},
        },
    }
    ad_nan = MassiveAdapter(
        settings=_make_settings(tmp_path, tier="starter"),
        http_client=httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, json=nan_quote_payload))),
    )
    q_nan = ad_nan.get_underlying_quote("NVDA")
    assert q_nan.price == pytest.approx(142.5)
    assert math.isfinite(q_nan.price)

    # 3. Pool key distinguishes different MASSIVE_API_KEY values
    close_shared_massive_adapter()
    cfg_a = _make_settings(tmp_path, api_key="KEY_ALPHA_111111")
    cfg_b = _make_settings(tmp_path, api_key="KEY_BETA_222222")
    pool_a = get_massive_adapter(cfg_a)
    pool_b = get_massive_adapter(cfg_b)
    assert pool_a is not pool_b
    assert pool_a.settings.resolve_massive_api_key() == "KEY_ALPHA_111111"
    assert pool_b.settings.resolve_massive_api_key() == "KEY_BETA_222222"
    close_shared_massive_adapter()


def test_massive_singleton_and_app_lifespan_hooks(tmp_path: Path) -> None:
    close_shared_massive_adapter()
    cfg = _make_settings(tmp_path)
    a1 = get_massive_adapter(cfg)
    a2 = get_massive_adapter(cfg)
    assert a1 is a2
    a1.close()
    assert a1._client.is_closed is False
    close_shared_massive_adapter()
    assert a1._client.is_closed is True

    # App lifespan seeds us_universe_symbols on startup and cleans up on shutdown
    db = DuckDBClient(tmp_path / "lifespan.duckdb", DEFAULT_SCHEMA_PATH)
    reset_db_singleton(db)
    with TestClient(create_app()):
        cnt = int(db.fetch_scalar("SELECT COUNT(*) FROM us_universe_symbols") or 0)
        assert cnt == 25
    reset_us_duckdb_singleton(None)
    reset_db_singleton(None)
