"""Security & Protocol tests for MeoZAdapter (key zero-leak, physical isolation, retry matrix)."""

from __future__ import annotations

import httpx
import pytest
from pydantic import SecretStr, ValidationError

from app.config import Settings
from app.connectors.meoz_adapter import (
    MeoZAdapter,
    MeoZBusinessPayload,
    MeoZError,
    MeoZForbiddenError,
    MeoZUnauthorizedError,
)


def _make_settings(tmp_path, api_key: str | None = "SECRET_TEST_KEY_999") -> Settings:
    return Settings(
        MEOZ_API_KEY=SecretStr(api_key) if api_key else None,
        MEOZ_AUTH_MODE="header",
        DUCKDB_PATH=str(tmp_path / "test.duckdb"),
    )


def test_business_payload_forbids_secret_and_node_keys() -> None:
    with pytest.raises(ValidationError):
        MeoZBusinessPayload(apiname="daily", params={}, apikey="bad")  # type: ignore[call-arg]

    with pytest.raises(ValidationError):
        MeoZBusinessPayload(apiname="daily", params={"api_key": "leak"})

    pure = MeoZBusinessPayload(apiname="daily", fields="symbol,close", params={"tradedate": "20261127"})
    d = pure.to_pure_dict()
    assert set(d.keys()) == {"apiname", "fields", "params"}
    assert "apikey" not in d


def test_history_endpoint_physical_isolation_never_falls_back_to_live(tmp_path) -> None:
    called_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        called_urls.append(str(request.url))
        raise httpx.ConnectTimeout("timeout")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    adapter = MeoZAdapter(settings=_make_settings(tmp_path), http_client=client)

    with pytest.raises(MeoZError) as exc:
        adapter.query("longhubang_stock", params={"tradedate": "20261127"}, force_history=True)

    assert len(called_urls) == 1
    assert "hist.meoz.cn" in called_urls[0]
    assert "SECRET_TEST_KEY_999" not in str(exc.value)


def test_intraday_node_timeout_failover_between_sz_and_sh(tmp_path) -> None:
    called_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        called_urls.append(str(request.url))
        if len(called_urls) == 1:
            raise httpx.ConnectTimeout("primary down")
        return httpx.Response(200, json={"code": 0, "data": [{"symbol": "600410", "close": 12.1}]})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    adapter = MeoZAdapter(settings=_make_settings(tmp_path), http_client=client)

    rows = adapter.query("daily", params={"tradedate": "20261127"}, task_id="task-alpha")
    assert len(called_urls) == 2
    assert called_urls[0] != called_urls[1]
    assert rows[0]["symbol"] == "600410"


def test_401_circuit_breaker_and_403_429_5xx_handling(tmp_path) -> None:
    sleeps: list[float] = []
    attempts = {"n": 0}

    # Test 429 Retry-After capped at 30s then succeed
    def handler_429(request: httpx.Request) -> httpx.Response:
        attempts["n"] += 1
        if attempts["n"] == 1:
            return httpx.Response(429, headers={"Retry-After": "90"})
        return httpx.Response(200, json=[{"ok": 1}])

    ad429 = MeoZAdapter(
        settings=_make_settings(tmp_path),
        http_client=httpx.Client(transport=httpx.MockTransport(handler_429)),
    )
    res = ad429.query("daily", params={"tradedate": "20261127"}, sleep_fn=sleeps.append)
    assert res == [{"ok": 1}]
    assert sleeps == [30.0]

    # Test 5xx 1s -> 3s -> 7s exponential backoff
    sleeps_5xx: list[float] = []
    ad5xx = MeoZAdapter(
        settings=_make_settings(tmp_path),
        http_client=httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(502))),
    )
    with pytest.raises(MeoZError):
        ad5xx.query("daily", params={"tradedate": "20261127"}, sleep_fn=sleeps_5xx.append)
    assert sleeps_5xx == [1.0, 3.0, 7.0]

    # Test 403 unauthorized plan degradation
    ad403 = MeoZAdapter(
        settings=_make_settings(tmp_path),
        http_client=httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(403))),
    )
    with pytest.raises(MeoZForbiddenError):
        ad403.query("limit_pool", params={"tradedate": "20261127"})
    assert "limit_pool" in ad403.status_summary()["unauthorized_ops"]

    # Test 401 circuit breaker — second call must NOT touch network
    hits = {"cnt": 0}

    def handler_401(_req: httpx.Request) -> httpx.Response:
        hits["cnt"] += 1
        return httpx.Response(401)

    ad401 = MeoZAdapter(
        settings=_make_settings(tmp_path),
        http_client=httpx.Client(transport=httpx.MockTransport(handler_401)),
    )
    with pytest.raises(MeoZUnauthorizedError):
        ad401.query("daily", params={"tradedate": "20261127"})
    with pytest.raises(MeoZUnauthorizedError):
        ad401.query("daily", params={"tradedate": "20261127"})
    assert hits["cnt"] == 1
    assert "SECRET_TEST_KEY_999" not in str(ad401.status_summary())
