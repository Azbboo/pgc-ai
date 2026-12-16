"""Encrypted operations alerts shared by the admin endpoints and the worker."""

from __future__ import annotations

import ipaddress
import json
import re
import shutil
import socket
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from time import monotonic
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

import httpx
from fastapi import HTTPException
from pydantic import BaseModel, Field, SecretStr

from app.auth.security import AuthUser
from app.config import Settings
from app.domains.admin.settings_store import (
    KEY_OPS_ALERT_CONFIG,
    KEY_OPS_ALERT_LAST_EVENT,
    get_setting,
    set_setting,
)
from app.domains.audit.client_errors import count_recent_client_errors
from app.domains.audit.logger import write_audit_log
from app.domains.overview.freshness import intraday_freshness
from app.infra.secret_crypto import decrypt_secret, encrypt_secret, is_encrypted_secret
from app.schemas import IntradayFreshnessStatus
from app.storage.duckdb_client import DuckDBClient

Provider = Literal["dingtalk", "feishu", "generic"]
Cooldown = Annotated[int, Field(ge=5, le=120, strict=True)]
DiskThreshold = Annotated[int, Field(ge=60, le=98, strict=True)]
StaleThreshold = Annotated[int, Field(ge=3, le=60, strict=True)]
_WEBHOOK_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="ops-webhook")


class OpsAlertConfig(BaseModel):
    enabled: bool = False
    provider: Provider = "dingtalk"
    webhook_url_enc: str = Field(default="", repr=False)
    cooldown_minutes: Cooldown = 15
    disk_threshold_pct: DiskThreshold = 85
    stale_threshold_minutes: StaleThreshold = 15


class OpsAlertConfigUpdateRequest(BaseModel):
    enabled: bool | None = None
    provider: Provider | None = None
    webhook_url: SecretStr | None = Field(default=None, max_length=512)
    clear_webhook: bool = False
    cooldown_minutes: Cooldown | None = None
    disk_threshold_pct: DiskThreshold | None = None
    stale_threshold_minutes: StaleThreshold | None = None


class OpsAlertConfigView(BaseModel):
    enabled: bool
    provider: Provider
    webhook_configured: bool
    webhook_preview: str
    cooldown_minutes: Cooldown
    disk_threshold_pct: DiskThreshold
    stale_threshold_minutes: StaleThreshold


class OpsAlertRuntime(BaseModel):
    disk_used_pct: float | None
    disk_free_gb: float | None
    intraday_freshness: IntradayFreshnessStatus
    recent_client_errors_24h: int
    last_alert_at: str | None
    last_alert_title: str


class OpsAlertOverviewResponse(BaseModel):
    config: OpsAlertConfigView
    runtime: OpsAlertRuntime


class OpsAlertTestResponse(BaseModel):
    ok: bool
    status_code: int | None
    message: str


def _require_public_ip(address: str) -> str:
    ip = ipaddress.ip_address(address)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    if (
        not ip.is_global
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_loopback
        or ip.is_unspecified
        or ip.is_link_local
        or ip.is_private
    ):
        raise ValueError("地址必须指向公网")
    return str(ip)


def validate_webhook_url(url: str) -> str:
    if len(url) > 512 or re.search(r"[\s\\\x00-\x1f\x7f]", url):
        raise ValueError("地址格式无效")
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    if (
        parsed.scheme != "https"
        or not host
        or parsed.username is not None
        or parsed.password is not None
        or parsed.port == 0
        or parsed.netloc.endswith(":")
        or "%" in host
        or len(host) > 253
    ):
        raise ValueError("请填写有效的公网 HTTPS 地址")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        labels = host.split(".")
        if (
            len(labels) < 2
            or host.endswith((".localhost", ".local", ".internal"))
            or not re.search("[a-z]", labels[-1])
            or re.fullmatch(r"0x[\da-f]+", labels[-1])
            or not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", part) for part in labels)
        ):
            raise ValueError("请填写有效的公网域名") from None
    else:
        _require_public_ip(host)
    # Refuse noncanonical bracket syntax, alternate host parsing and port ambiguity.
    authority = f"[{host}]" if ":" in host else host
    if parsed.port is not None:
        authority += f":{parsed.port}"
    if parsed.netloc.lower() != authority:
        raise ValueError("域名或端口格式无效")
    return url


def resolve_webhook_host(host: str, port: int) -> str:
    records = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    addresses = [_require_public_ip(record[4][0]) for record in records]
    if not addresses:
        raise ValueError("无法解析域名")
    return addresses[0]


def mask_webhook_url(plaintext: str) -> str:
    if not plaintext:
        return ""
    try:
        parsed = urlsplit(validate_webhook_url(plaintext))
    except ValueError:
        return ""
    # Only constant, public route components may appear in a preview.
    prefix = "/"
    if parsed.path == "/robot/send":
        prefix = "/robot/send?"
    elif parsed.path.startswith("/open-apis/bot/v2/hook/"):
        prefix = "/open-apis/bot/v2/hook/"
    return f"https://{parsed.netloc}{prefix}…"


def _payload(provider: Provider, title: str, message: str, severity: str, alert_key: str) -> dict[str, Any]:
    if provider == "dingtalk":
        return {"msgtype": "markdown", "markdown": {"title": title, "text": f"### {title}\n{message}"}}
    if provider == "feishu":
        return {"msg_type": "text", "content": {"text": f"{title}\n{message}"}}
    return {
        "event": alert_key,
        "severity": severity,
        "title": title,
        "message": message,
        "timestamp": datetime.now(UTC).isoformat(),
    }


class _PinnedTransport(httpx.HTTPTransport):
    """Connect only to a checked IP. Keep the private path out of HTTPX request logs."""

    def __init__(self, target: httpx.URL):
        super().__init__(trust_env=False)
        self.target = target

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        public_url = request.url
        request.url = self.target
        try:
            return super().handle_request(request)
        finally:
            request.url = public_url


def _provider_accepted(response: httpx.Response, provider: Provider, deadline: float) -> bool:
    if not response.is_success or provider == "generic":
        return response.is_success
    # Both chat providers can reject delivery with HTTP 200. Never echo their body.
    body = bytearray()
    for chunk in response.iter_raw():
        body.extend(chunk)
        if monotonic() >= deadline or len(body) > 16384:
            return False
    data = json.loads(body)
    key = "errcode" if provider == "dingtalk" else "code"
    return isinstance(data, dict) and data.get(key, data.get("StatusCode")) in (0, "0")


def send_ops_webhook(
    config: OpsAlertConfig,
    *,
    title: str,
    message: str,
    severity: str,
    alert_key: str,
    settings: Settings | None = None,
) -> OpsAlertTestResponse:
    # HTTPX timeouts bound individual operations, not DNS or a slowly streaming response.
    deadline = monotonic() + 5.0
    job = _WEBHOOK_POOL.submit(
        _deliver_webhook, config, settings, _payload(config.provider, title, message, severity, alert_key), deadline
    )
    try:
        return job.result(timeout=max(0.0, deadline - monotonic()))
    except TimeoutError:
        job.cancel()
        return OpsAlertTestResponse(ok=False, status_code=None, message="发送超时，请稍后重试")


def _deliver_webhook(
    config: OpsAlertConfig, settings: Settings | None, payload: dict[str, Any], deadline: float,
) -> OpsAlertTestResponse:
    code = None
    ok = False
    try:
        url = validate_webhook_url(_webhook(config, settings))
        parsed = urlsplit(url)
        host = parsed.hostname or ""
        ip = resolve_webhook_host(host, parsed.port or 443)
        if monotonic() >= deadline:
            raise TimeoutError
        target = httpx.URL(url).copy_with(host=ip, fragment=None)
        with (
            httpx.Client(
                transport=_PinnedTransport(target),
                timeout=httpx.Timeout(5.0, connect=2.0, read=3.0, write=3.0),
                follow_redirects=False,
                trust_env=False,
            ) as client,
            client.stream(
                "POST",
                f"https://{parsed.netloc}/",
                json=payload,
                headers={"Accept-Encoding": "identity"},
                extensions={"sni_hostname": host},
            ) as response,
        ):
            code = response.status_code
            ok = monotonic() < deadline and _provider_accepted(response, config.provider, deadline)
    except (OSError, ValueError, httpx.HTTPError, httpx.InvalidURL):
        pass
    return OpsAlertTestResponse(
        ok=ok,
        status_code=code,
        message="告警已发送" if ok else "发送失败，请检查接收地址和服务状态",
    )


def _webhook(config: OpsAlertConfig, settings: Settings | None) -> str:
    if not is_encrypted_secret(config.webhook_url_enc):
        return ""
    return decrypt_secret(config.webhook_url_enc, settings=settings)


def load_ops_alert_config(db: DuckDBClient) -> OpsAlertConfig:
    config = OpsAlertConfig.model_validate(get_setting(db, KEY_OPS_ALERT_CONFIG) or {})
    if not is_encrypted_secret(config.webhook_url_enc):
        config.webhook_url_enc = ""
    return config


def record_alert_event(db: DuckDBClient, title: str) -> None:
    set_setting(
        db,
        KEY_OPS_ALERT_LAST_EVENT,
        {
            "last_alert_at": datetime.now(UTC).isoformat(),
            "last_alert_title": title,
        },
    )


def disk_usage(settings: Settings) -> tuple[float | None, float | None]:
    try:
        usage = shutil.disk_usage(settings.resolved_duckdb_path().parent)
    except OSError:
        return None, None
    return (100 * usage.used / usage.total if usage.total else None), round(usage.free / (1024**3), 2)


def ops_alert_overview(db: DuckDBClient, settings: Settings) -> OpsAlertOverviewResponse:
    config = load_ops_alert_config(db)
    preview = mask_webhook_url(_webhook(config, settings))
    event = get_setting(db, KEY_OPS_ALERT_LAST_EVENT) or {}
    used, free = disk_usage(settings)
    return OpsAlertOverviewResponse(
        config=OpsAlertConfigView(
            **config.model_dump(exclude={"webhook_url_enc"}),
            webhook_configured=bool(preview),
            webhook_preview=preview,
        ),
        runtime=OpsAlertRuntime(
            disk_used_pct=round(used, 2) if used is not None else None,
            disk_free_gb=free,
            intraday_freshness=intraday_freshness(db, settings),
            recent_client_errors_24h=count_recent_client_errors(db),
            last_alert_at=event.get("last_alert_at"),
            last_alert_title=event.get("last_alert_title", ""),
        ),
    )


def update_ops_alerts(
    db: DuckDBClient,
    settings: Settings,
    actor: AuthUser,
    body: OpsAlertConfigUpdateRequest,
    ip_address: str,
) -> OpsAlertOverviewResponse:
    patch = body.model_dump(exclude={"webhook_url", "clear_webhook"}, exclude_none=True)
    url = body.webhook_url.get_secret_value().strip() if body.webhook_url else ""
    replacement = None
    if body.clear_webhook:
        replacement = ""
    elif url:
        try:
            validate_webhook_url(url)
        except ValueError:
            raise HTTPException(400, "请填写有效的公网 HTTPS 接收地址") from None
        replacement = encrypt_secret(url, settings=settings)
    with db.oltp_transaction() as tx:
        # Serialize partial updates so a concurrent edit cannot reinstate a cleared webhook.
        if hasattr(tx, "oltp"):
            tx.execute(
                "INSERT INTO platform_settings(setting_key,value_json) VALUES(?,?) "
                "ON CONFLICT(setting_key) DO NOTHING",
                [KEY_OPS_ALERT_CONFIG, "{}"],
            )
            tx.fetch_scalar(
                "SELECT setting_key FROM platform_settings WHERE setting_key=? FOR UPDATE",
                [KEY_OPS_ALERT_CONFIG],
            )
        old = load_ops_alert_config(tx)
        config = old.model_copy(update=patch)
        if replacement is not None:
            config.webhook_url_enc = replacement
        set_setting(tx, KEY_OPS_ALERT_CONFIG, config.model_dump(), updated_by=actor.user_id)
        try:
            write_audit_log(
                tx,
                category="admin_action",
                action="ops_alert_config_update",
                resource_type="platform_settings",
                resource_id=KEY_OPS_ALERT_CONFIG,
                actor_user_id=actor.user_id,
                actor_username=actor.username,
                ip_address=ip_address,
                detail={
                    **patch,
                    "webhook_changed": config.webhook_url_enc != old.webhook_url_enc,
                    "webhook_configured": bool(config.webhook_url_enc),
                },
                required=True,
            )
        except RuntimeError:
            raise HTTPException(503, "暂时无法保存告警配置") from None
    return ops_alert_overview(db, settings)


def send_test_alert(db: DuckDBClient, settings: Settings) -> OpsAlertTestResponse:
    config = load_ops_alert_config(db)
    if not _webhook(config, settings):
        raise HTTPException(400, "请先配置告警接收地址")
    title = "运维告警测试"
    result = send_ops_webhook(
        config,
        title=title,
        message="这是一条测试消息。",
        severity="info",
        alert_key="test",
        settings=settings,
    )
    if result.ok:
        record_alert_event(db, title)
    return result
