"""Operations endpoints with isolated storage and mocked DNS/HTTP only."""

import json
import logging
import secrets
import socket
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import DEFAULT_SCHEMA_PATH
from app.domains.admin import ops_alerts as alerts
from app.domains.admin.settings_store import KEY_OPS_ALERT_CONFIG, get_setting
from app.infra.secret_crypto import encrypt_secret
from app.main import create_app
from app.storage.duckdb_client import DuckDBClient, reset_db_singleton
from tests.test_adr003_m4_ops_and_contract import _create_user_and_headers

ALERTS = "/api/v1/admin/ops/alerts"
ERRORS = "/api/v1/admin/ops/client-errors"
REPORT = "/api/v1/telemetry/client-error"


@pytest.fixture()
def desk(tmp_path, public_workspace):
    db = DuckDBClient(tmp_path / "ops.duckdb", DEFAULT_SCHEMA_PATH)
    reset_db_singleton(db)
    try:
        with TestClient(create_app()) as client:
            _, admin = _create_user_and_headers(db, username="opsadmin", role="admin")
            _, trader = _create_user_and_headers(db, username="opsuser")
            yield client, db, admin, trader
    finally:
        reset_db_singleton(None)


@pytest.mark.parametrize(
    "url",
    [
        "http://example.com",
        "https://localhost",
        "https://localhost.local",
        "https://a.internal",
        "https://quant-api",
        "https://web",
        "https://redis",
        "https://postgres",
        "https://host",
        "https://127.0.0.1",
        "https://10.0.0.1",
        "https://192.168.0.1",
        "https://169.254.169.254",
        "https://224.0.0.1",
        "https://0.0.0.0",
        "https://[::1]",
        "https://[::ffff:127.0.0.1]",
        "https://[fe80::1]",
        "https://[::]",
        "https://127.1",
        "https://bad..example",
        "https://@example.com",
        "https://user@example.com",
        "https://:x@example.com",
        "https://example.com:65536",
        "https://example.com/\n",
        "https://foo.com/" + "x" * 500,
    ],
)
def test_invalid_address(url):
    with pytest.raises(ValueError):
        alerts.validate_webhook_url(url)


def test_config_and_permissions(desk):
    client, db, admin, trader = desk
    for method, path in [("GET", ALERTS), ("PUT", ALERTS), ("POST", ALERTS + "/test"), ("GET", ERRORS)]:
        assert client.request(method, path, json={}).status_code == 401
        assert client.request(method, path, json={}, headers=trader).status_code == 403
    initial = client.get(ALERTS, headers=admin).json()
    assert initial["config"] == {
        "enabled": False,
        "webhook_configured": False,
        "webhook_preview": "",
        "provider": "dingtalk",
        "cooldown_minutes": 15,
        "disk_threshold_pct": 85,
        "stale_threshold_minutes": 15,
    }
    assert initial["runtime"]["last_alert_at"] is None
    assert initial["runtime"]["intraday_freshness"]["status"] in ("live", "stale", "closed")
    assert client.post(ALERTS + "/test", headers=admin).status_code == 400
    for key, value in [("cooldown_minutes", 4), ("disk_threshold_pct", 99), ("stale_threshold_minutes", 61)]:
        assert client.put(ALERTS, json={key: value}, headers=admin).status_code == 422
    marker = secrets.token_hex(15)
    bad = client.put(ALERTS, headers=admin, json={"webhook_url": "https://localhost/" + marker})
    assert bad.status_code == 400 and marker not in bad.text
    malformed = client.put(ALERTS, headers=admin, json={"webhook_url": [marker]})
    assert malformed.status_code == 422 and marker not in malformed.text
    base = "https://open.feishu.cn/open-apis/bot/v2/hook/"
    res = client.put(
        ALERTS,
        headers=admin,
        json={
            "provider": "feishu",
            "enabled": True,
            "webhook_url": base + marker + "?a=" + marker + "#" + marker,
        },
    )
    assert res.status_code == 200 and marker not in res.text and "enc:v1:" not in res.text
    config = res.json()["config"]
    assert config["webhook_preview"] == base + "…" and config["webhook_configured"]
    stored = get_setting(db, KEY_OPS_ALERT_CONFIG)
    encrypted = stored["webhook_url_enc"]
    assert encrypted.startswith("enc:v1:") and marker not in str(stored)
    for patch in [{"cooldown_minutes": 5}, {"webhook_url": " "}]:
        assert client.put(ALERTS, headers=admin, json=patch).json()["config"]["webhook_configured"]
        assert get_setting(db, KEY_OPS_ALERT_CONFIG)["webhook_url_enc"] == encrypted
    clear = client.put(ALERTS, headers=admin, json={"clear_webhook": True})
    assert not clear.json()["config"]["webhook_configured"]
    assert get_setting(db, KEY_OPS_ALERT_CONFIG)["webhook_url_enc"] == ""
    audit = db.fetchall_dicts("SELECT * FROM audit_logs WHERE action = 'ops_alert_config_update'")
    assert len(audit) == 4 and marker not in str(audit) and encrypted not in str(audit)


def _dns(monkeypatch, *addresses):
    resolve = Mock(return_value=[(0, 0, 0, "", (ip, 443)) for ip in addresses])
    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    return resolve


def _send(provider="dingtalk"):
    config = alerts.OpsAlertConfig(provider=provider, webhook_url_enc=encrypt_secret("https://example.org/"))
    return alerts.send_ops_webhook(config, title="运维", message="测试", severity="info", alert_key="check")


def test_total_budget_includes_queue_time_and_cancels_pending_delivery(monkeypatch):
    clock = Mock(return_value=100.0)
    job = Mock()
    job.result.side_effect = TimeoutError

    def submit(*args):
        clock.return_value += 1.5
        return job

    monkeypatch.setattr(alerts, "monotonic", clock)
    monkeypatch.setattr(alerts._WEBHOOK_POOL, "submit", submit)
    assert not _send().ok
    job.result.assert_called_once_with(timeout=3.5)
    job.cancel.assert_called_once()


def test_slow_resolution_never_starts_late_webhook(monkeypatch):
    clock = Mock(return_value=100.0)

    def late_address(host, port):
        clock.return_value += 5.1
        return "8.8.8.8"

    monkeypatch.setattr(alerts, "monotonic", clock)
    monkeypatch.setattr(alerts, "resolve_webhook_host", late_address)
    transport = Mock(side_effect=AssertionError)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", transport)
    assert not _send().ok
    transport.assert_not_called()


def test_private_or_mixed_resolution_never_connects(monkeypatch):
    transport = Mock(side_effect=AssertionError)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", transport)
    for private in ["10.0.0.1", "127.0.0.1", "169.254.169.254", "::1", "ff02::1"]:
        _dns(monkeypatch, "8.8.8.8", private)
        assert not _send().ok
    _dns(monkeypatch)
    assert not _send().ok
    transport.assert_not_called()


@pytest.mark.parametrize("provider", ["dingtalk", "feishu", "generic"])
def test_payloads_and_pinned_connection(monkeypatch, provider):
    resolve = _dns(monkeypatch, "8.8.8.8")
    sent = []

    def deliver(self, request):
        assert request.url.host == "8.8.8.8"
        assert request.headers["host"] == request.extensions["sni_hostname"] == "example.org"
        assert request.extensions["timeout"] == {"pool": 5.0, "connect": 2.0, "read": 3.0, "write": 3.0}
        sent.append(json.loads(request.content))
        return httpx.Response(200, stream=httpx.ByteStream(b'{"errcode":0,"code":0}'))

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", deliver)
    assert _send(provider).ok
    resolve.assert_called_once()
    (payload,) = sent
    if provider == "dingtalk":
        assert payload == {"msgtype": "markdown", "markdown": {"title": "运维", "text": "### 运维\n测试"}}
    elif provider == "feishu":
        assert payload == {"msg_type": "text", "content": {"text": "运维\n测试"}}
    else:
        assert datetime.fromisoformat(payload.pop("timestamp")).tzinfo == UTC
        assert payload == {"event": "check", "severity": "info", "title": "运维", "message": "测试"}


def test_test_alert_does_not_follow_redirect_or_echo_sensitive_values(desk, monkeypatch, caplog):
    client, _, admin, _ = desk
    marker = secrets.token_hex(16)
    base = "https://oapi.dingtalk.com/robot/send?"
    url = base + "access_token=" + marker
    preview = client.put(ALERTS, json={"webhook_url": url}, headers=admin).json()["config"]["webhook_preview"]
    assert preview == base + "…"
    _dns(monkeypatch, "8.8.8.8")
    caplog.set_level(logging.INFO)
    codes = iter([302, 200, 200])
    acknowledgments = iter([1, 0])

    def deliver(self, request):
        assert marker in request.url.query.decode()
        if next(codes) == 302:
            return httpx.Response(302, headers={"Location": "https://127.0.0.1/"})
        body = json.dumps({"errcode": next(acknowledgments), "errmsg": marker}).encode()
        return httpx.Response(200, stream=httpx.ByteStream(body))

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", deliver)
    for expected, status in [(False, 302), (False, 200), (True, 200)]:
        res = client.post(ALERTS + "/test", headers=admin)
        assert res.status_code == 200 and marker not in res.text and marker not in caplog.text
        assert res.json()["ok"] is expected and res.json()["status_code"] == status
        runtime = client.get(ALERTS, headers=admin).json()["runtime"]
        assert bool(runtime["last_alert_at"]) is expected and bool(runtime["last_alert_title"]) is expected


def test_anonymous_telemetry_skips_guest_settings(desk, monkeypatch):
    client, *_ = desk
    guest = Mock(side_effect=AssertionError("Unexpected guest workspace lookup"))
    monkeypatch.setattr("app.domains.registry.guest_workspace_enabled", guest)
    response = client.post(REPORT, json={"route": "/review", "message": "加载失败"})
    assert response.status_code == 401
    guest.assert_not_called()


def test_client_report_scrubs_relative_queries_and_fragments(desk):
    client, db, admin, trader = desk
    report = {
        "route": "auth?code=sample#private",
        "message": "加载失败？请重试 auth?code=sample#private，查看 main.js?invite=sample#private。",
        "stack_summary": "?token=xyz#frag foo/bar?a=1#b #private at view.js:210",
    }
    assert client.post(REPORT, json=report, headers=trader).status_code == 200
    detail = db.fetch_scalar("SELECT detail_json FROM audit_logs WHERE action='client_runtime_error'")
    for secret in ("code=sample", "invite=sample", "#private", "xyz", "#frag", "?a=1", "#b"):
        assert secret not in str(detail)
    (row,) = client.get(ERRORS, headers=admin).json()["items"]
    assert row["route"] == "auth"
    assert row["message"] == "加载失败？请重试 auth，查看 main.js。"
    assert row["stack_summary"].split() == ["foo/bar", "at", "view.js:210"]


def test_apostrophes_do_not_expose_telemetry_queries_in_audit_log(desk):
    client, db, _, trader = desk
    report = {
        "route": "user?name=o'connor&code=secret#private",
        "message": "加载 user?name=o'connor&code=secret#private，检查 o'connor?code=secret#private",
        "stack_summary": "'auth?name=o'connor&code=secret#private' view.js:210",
    }
    assert client.post(REPORT, json=report, headers=trader).status_code == 200
    row = db.fetchone_dict("SELECT * FROM audit_logs WHERE action='client_runtime_error'")
    for sensitive in ("name=o", "&code", "secret", "#private"):
        assert sensitive not in str(row)
    detail = json.loads(row["detail_json"])
    assert detail["message"] == "加载 user，检查 o'connor"
    assert detail["stack_summary"].endswith("view.js:210")


def test_client_reports_private_and_rate_limited(desk):
    client, db, admin, trader = desk
    marker = secrets.token_hex(12)
    path = "/review/" + "a" * 85
    report = {
        "route": path + "?view=" + marker + "#" + marker,
        "message": f"错误 Bearer {marker} token={marker} api_key={marker} password={marker}",
        "stack_summary": f"frame eyJ{marker}.a.b access_token={marker} at /main.js?x={marker} /hook/{marker}",
        "source": "unhandled_rejection",
        "app_version": "7.1",
    }
    assert client.post(REPORT, json=report).status_code == 401
    invalid = client.post(REPORT, headers=trader, json={**report, "message": marker * 20})
    assert invalid.status_code == 422 and marker not in invalid.text
    for _ in range(10):
        res = client.post(REPORT, headers=trader, json=report)
        assert res.status_code == 200 and res.json() == {"accepted": True}
    blocked = client.post(REPORT, headers=trader, json=report)
    assert blocked.status_code == 429 and 0 < int(blocked.headers["Retry-After"]) <= 300
    logs = db.fetchall_dicts("SELECT * FROM audit_logs WHERE action='client_runtime_error'")
    assert len(logs) == 10 and marker not in str(logs)
    assert logs[0]["resource_type"] == "frontend" and logs[0]["resource_id"] == path[:64]
    db.execute(
        "UPDATE audit_logs SET created_at=? WHERE log_id=?",
        [(datetime.now(UTC) - timedelta(days=2)).replace(tzinfo=None), logs[0]["log_id"]],
    )
    assert client.get(ERRORS + "?limit=101", headers=admin).status_code == 422
    data = client.get(ERRORS + "?limit=1", headers=admin).json()
    assert marker not in str(data) and data["total_24h"] == 9
    (row,) = data["items"]
    assert row["route"] == path and row["username"] == "opsuser" and row["app_version"] == "7.1"
    assert row["device_label"] and row["source"] == "unhandled_rejection"
    assert "REDACTED" in row["message"] and "REDACTED" in row["stack_summary"]
    assert client.post(REPORT, headers=admin, json={"route": "/#x", "message": "错误"}).status_code == 200
    assert client.get(ALERTS, headers=admin).json()["runtime"]["recent_client_errors_24h"] == 10


def test_failed_audit_does_not_acknowledge_report_or_commit_config(desk, monkeypatch):
    client, db, admin, trader = desk
    execute = db.execute

    def fail_audit(sql, *args):
        if "INSERT INTO audit_logs" in sql:
            raise RuntimeError
        return execute(sql, *args)

    monkeypatch.setattr(db, "execute", fail_audit)
    res = client.post(REPORT, headers=trader, json={"route": "/review", "message": "错误"})
    assert res.status_code == 503
    assert client.put(ALERTS, headers=admin, json={"enabled": True}).status_code == 503
    assert get_setting(db, KEY_OPS_ALERT_CONFIG) is None
