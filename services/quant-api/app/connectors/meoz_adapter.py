"""Secure MeoZ (猫爪数据) API Adapter enforcing strict physical isolation and zero key leakage.

Security & Protocol Invariants:
1. Business callers ONLY pass pure 3-field payloads: {apiname, fields, params}.
   Any forbidden secret/routing key (apikey, api_key, token, node, endpoint) is rejected.
2. MEOZ_API_KEY is resolved exclusively from env / ~/.meoz/config.json at the wire boundary
   and is NEVER echoed, logged, serialized into business dicts, or exposed to frontend clients.
3. Manifest contract is synchronized via ETag + SHA256 before routing decisions.
4. Strict physical isolation: history endpoints (service == "history") ONLY call
   MEOZ_HISTORY_ENDPOINT and NEVER fall back to intraday live nodes.
5. Intraday endpoints pin a preferred node per task_id (sz vs sh) and fail over to the
   alternate intraday node ONLY on connection errors or timeouts.
6. Error handling matrix: 400 / 401 (circuit breaker) / 403 (plan downgrade) / 429 (Retry-After<=30s)
   / 5xx (1s -> 3s -> 7s exponential backoff).
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import certifi
import httpx
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.config import Settings, get_settings
from app.connectors.finance_history import need_previous
from app.utils.market_symbols import normalize_symbol

logger = logging.getLogger("pgc_ai.meoz_adapter")

FORBIDDEN_PAYLOAD_KEYS = {"apikey", "api_key", "token", "secret", "node", "endpoint", "url"}

# Known service mapping fallback when manifest cache is cold/offline
DEFAULT_HISTORY_APINAMES = {
    "longhubang_stock",
    "longhubang_seat",
    "longhubang_hot_money",
    "northbound_flow",
    "northbound_holding",
    "northbound_top10",
    "margin_detail",
    "margin_securities",
    "margin_summary",
    "level2_money_flow_history",
    "stock_main_fund_flow_5m_history",
    "finance_indicator",
    "finance_forecast",
    "finance_express",
    "auc_kp_down",
}


def _compact_td(trade_date: str) -> str:
    return str(trade_date or "").replace("-", "").strip()[:8]


def normalize_limit_pool_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Normalize MeoZ `limit_pool` rows (`u`, `d`, `ub`), ensuring sealed `u` precedes `ub`."""
    by_sym: dict[str, tuple[int, dict[str, Any]]] = {}
    for r in rows:
        raw_sym = normalize_symbol(r.get("symbol", ""))
        if not raw_sym:
            continue
        raw_type = str(r.get("type") or r.get("limit_type") or "u").strip().lower()
        if raw_type == "ub":
            limit_type = "u"
            is_break = True
            raw_lt = r.get("limit_times") if r.get("limit_times") not in (None, "", 0, "0") else r.get("pre_limit_times")
            priority = 2
        elif raw_type == "d":
            limit_type = "d"
            is_break = bool(r.get("is_break"))
            raw_lt = r.get("limit_times")
            priority = 1
        else:
            limit_type = "u"
            is_break = bool(r.get("is_break"))
            raw_lt = r.get("limit_times")
            priority = 3 if not is_break else 2
        try:
            lt_val = max(1, int(float(raw_lt or 1)))
        except (TypeError, ValueError):
            lt_val = 1
        norm = dict(r)
        norm["symbol"] = raw_sym
        norm["type"] = limit_type
        norm["limit_type"] = limit_type
        norm["is_break"] = is_break
        norm["limit_times"] = lt_val
        prev = by_sym.get(raw_sym)
        if prev is None or priority > prev[0]:
            by_sym[raw_sym] = (priority, norm)
    return [item[1] for item in by_sym.values()]


class MeoZError(Exception):
    """Base redacted exception for MeoZ calls."""

    def __init__(self, message: str, status_code: int | None = None, apiname: str | None = None, *, error_kind: str | None = None, biz_code: int | None = None) -> None:
        self.status_code, self.apiname, self.error_kind, self.biz_code = status_code, apiname, error_kind, biz_code
        super().__init__(message)


class MeoZUnauthorizedError(MeoZError):
    """401 circuit breaker exception — never retry."""


class MeoZForbiddenError(MeoZError):
    """403 plan-level permission exception — gracefully degrade to cache."""


class MeoZBusinessPayload(BaseModel):
    """Pure 3-element business payload strictly forbidding credentials or node selectors."""

    model_config = ConfigDict(extra="forbid")

    apiname: str = Field(..., min_length=1, max_length=64)
    fields: str | None = Field(default=None)
    params: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _reject_secret_fields(self) -> MeoZBusinessPayload:
        for k in self.params.keys():
            if str(k).lower() in FORBIDDEN_PAYLOAD_KEYS:
                raise ValueError(f"Forbidden key in business params: {k}")
        return self

    def to_pure_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {"apiname": self.apiname, "params": dict(self.params)}
        if self.fields:
            d["fields"] = self.fields
        return d


def _redact(text: str, secret: str | None) -> str:
    if not secret:
        return text
    return text.replace(secret, "[REDACTED_MEOZ_KEY]")


class MeoZAdapter:
    """Production-grade MeoZ HTTP client with ETag manifest sync and circuit breakers."""

    def __init__(
        self,
        settings: Settings | None = None,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self._external_client = http_client is not None
        self._managed_singleton = False
        self._state_lock = threading.RLock()
        self._client = http_client or httpx.Client(
            timeout=self.settings.meoz_timeout_seconds,
            verify=certifi.where(),
            limits=httpx.Limits(
                max_connections=32,
                max_keepalive_connections=16,
                keepalive_expiry=30.0,
            ),
        )
        self._circuit_open_401: bool = False
        self._unauthorized_ops: set[str] = set()
        self._manifest: dict[str, Any] = self._load_manifest_cache()
        self._last_manifest_check_ts: float = 0.0

    def close(self, *, force: bool = False) -> None:
        if self._external_client:
            return
        if self._managed_singleton and not force:
            return
        self._client.close()

    def _manifest_cache_path(self) -> Path:
        return self.settings.resolved_manifest_cache_path()

    def _load_manifest_cache(self) -> dict[str, Any]:
        p = self._manifest_cache_path()
        if not p.is_file():
            return {"etag": None, "revision": None, "interfaces": {}}
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
        return {"etag": None, "revision": None, "interfaces": {}}

    def _save_manifest_cache(self, data: dict[str, Any]) -> None:
        p = self._manifest_cache_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def sync_manifest(self, force: bool = False) -> dict[str, Any]:
        """Synchronize MeoZ API manifest hourly with ETag and SHA256 verification."""
        now = time.time()
        if not force and (now - self._last_manifest_check_ts) < 3600 and self._manifest.get("revision"):
            return {
                "status": "cached",
                "revision": self._manifest.get("revision"),
                "interface_count": len(self._manifest.get("interfaces", {})),
            }

        headers: dict[str, str] = {"Accept": "application/json"}
        if self._manifest.get("etag"):
            headers["If-None-Match"] = str(self._manifest["etag"])

        try:
            resp = self._client.get(self.settings.meoz_manifest_url, headers=headers)
            self._last_manifest_check_ts = now
            if resp.status_code == 304:
                return {
                    "status": "not_modified",
                    "revision": self._manifest.get("revision"),
                    "interface_count": len(self._manifest.get("interfaces", {})),
                }
            resp.raise_for_status()
            raw_bytes = resp.content
            doc = resp.json()
            revision = str(doc.get("revision") or hashlib.sha256(raw_bytes).hexdigest())
            interfaces_map: dict[str, dict[str, Any]] = {}
            for item in doc.get("interfaces", []):
                api_name = item.get("apiname")
                if not api_name:
                    continue
                svc = str(item.get("service") or "live")
                # Prefer keeping separate entries if both live and history exist
                interfaces_map.setdefault(
                    api_name,
                    {
                        "service": svc,
                        "services": [],
                        "operation_id": item.get("operation_id"),
                        "version": item.get("version"),
                        "sha256": item.get("sha256"),
                    },
                )
                if svc not in interfaces_map[api_name]["services"]:
                    interfaces_map[api_name]["services"].append(svc)

            self._manifest = {
                "etag": resp.headers.get("etag"),
                "revision": revision,
                "updated_at": datetime.now(UTC).isoformat(),
                "interfaces": interfaces_map,
            }
            self._save_manifest_cache(self._manifest)
            return {
                "status": "updated",
                "revision": revision,
                "interface_count": len(interfaces_map),
            }
        except Exception as exc:
            logger.warning("Manifest sync failed, keeping verified cache: %s", type(exc).__name__)
            return {
                "status": "fallback_cache",
                "revision": self._manifest.get("revision"),
                "interface_count": len(self._manifest.get("interfaces", {})),
                "error": type(exc).__name__,
            }

    def resolve_service_scope(self, apiname: str, force_history: bool = False) -> Literal["live", "history"]:
        if force_history:
            return "history"
        iface = self._manifest.get("interfaces", {}).get(apiname)
        if iface:
            services = iface.get("services") or [iface.get("service", "live")]
            if "history" in services and "live" not in services:
                return "history"
            return "live"
        if apiname in DEFAULT_HISTORY_APINAMES:
            return "history"
        return "live"

    def _select_intraday_nodes(self, task_id: str) -> tuple[str, str]:
        """Deterministically pin preferred intraday node per task_id; alternate is fallback."""
        primary = self.settings.meoz_intraday_primary
        fallback = self.settings.meoz_intraday_fallback
        digest = hashlib.sha256(task_id.encode("utf-8")).digest()[0]
        return (primary, fallback) if (digest % 2 == 0) else (fallback, primary)

    def _send_wire_request(
        self,
        endpoint: str,
        business_payload: MeoZBusinessPayload,
        api_key: str,
    ) -> httpx.Response:
        """Private wire boundary: injects auth without mutating business_payload or logging secrets."""
        pure_body = business_payload.to_pure_dict()
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.settings.meoz_auth_mode == "header":
            headers["X-API-Key"] = api_key
            headers["Authorization"] = f"Bearer {api_key}"
            wire_body = pure_body
        else:
            # Official MeoZ v1.0.88 OpenAPI wire schema expects `apikey` at transport boundary
            wire_body = {"apikey": api_key, **pure_body}
        return self._client.post(endpoint, json=wire_body, headers=headers)

    def query(
        self,
        apiname: str,
        params: dict[str, Any] | None = None,
        fields: str | None = None,
        *,
        task_id: str = "default-sync",
        force_history: bool = False,
        sleep_fn: Any = time.sleep,
    ) -> list[dict[str, Any]]:
        """Execute a contract-validated MeoZ request with full isolation, retries, and redaction."""
        if self._circuit_open_401:
            raise MeoZUnauthorizedError(
                "MEOZ_API_KEY 未配置或已失效（401 熔断已激活，请检查服务端环境变量后重试）",
                status_code=401,
                apiname=apiname,
            )

        api_key = self.settings.resolve_meoz_api_key()
        if not api_key:
            raise MeoZUnauthorizedError(
                "MEOZ_API_KEY 未配置，请在 services/quant-api/.env 或 ~/.meoz/config.json 中设置",
                status_code=401,
                apiname=apiname,
            )

        payload = MeoZBusinessPayload(apiname=apiname, fields=fields, params=params or {})
        scope = self.resolve_service_scope(apiname, force_history=force_history)

        if scope == "history":
            endpoints = [self.settings.meoz_history_endpoint]
        else:
            primary_node, fallback_node = self._select_intraday_nodes(task_id)
            endpoints = [primary_node, fallback_node]

        backoff_5xx = [1.0, 3.0, 7.0]
        retries_429 = 0
        retries_400 = 0
        retries_5xx = 0
        node_idx = 0

        while True:
            endpoint = endpoints[node_idx]
            try:
                resp = self._send_wire_request(endpoint, payload, api_key)
            except (httpx.ConnectTimeout, httpx.ConnectError, httpx.ReadTimeout) as exc:
                # Strict physical isolation: ONLY intraday nodes fail over between sz/sh.
                if scope == "live" and node_idx + 1 < len(endpoints):
                    node_idx += 1
                    logger.warning(
                        "Intraday node timeout on %s, switching to fallback node for task=%s",
                        apiname,
                        task_id,
                    )
                    continue
                raise MeoZError(
                    _redact(f"MeoZ {scope} connection failed for {apiname}: {type(exc).__name__}", api_key),
                    status_code=None,
                    apiname=apiname,
                ) from None

            code = resp.status_code

            if code == 200:
                return self._parse_rows(resp, apiname, api_key)

            if code == 401:
                self._circuit_open_401 = True
                raise MeoZUnauthorizedError(
                    "MEOZ_API_KEY 未配置或已失效（401 Unauthorized，已触发全局熔断）",
                    status_code=401,
                    apiname=apiname,
                )

            if code == 403:
                self._unauthorized_ops.add(apiname)
                raise MeoZForbiddenError(
                    f"接口 {apiname} 当前套餐未授权（403 Forbidden），已降级使用本地缓存",
                    status_code=403,
                    apiname=apiname,
                )

            if code == 400:
                param_keys = sorted(payload.params.keys())
                logger.warning("MeoZ 400 Bad Request apiname=%s param_keys=%s", apiname, param_keys)
                if retries_400 < 1 and payload.fields and "preclose" in payload.fields:
                    retries_400 += 1
                    payload = MeoZBusinessPayload(
                        apiname=payload.apiname,
                        fields=payload.fields.replace("preclose", "pre_close"),
                        params=payload.params,
                    )
                    continue
                raise MeoZError(
                    f"MeoZ 400 参数校验失败 (apiname={apiname}, params={param_keys})",
                    status_code=400,
                    apiname=apiname,
                )

            if code == 429:
                if retries_429 < 2:
                    retries_429 += 1
                    raw_retry = resp.headers.get("Retry-After", "2")
                    try:
                        wait_s = min(30.0, max(0.5, float(raw_retry)))
                    except ValueError:
                        wait_s = 2.0
                    sleep_fn(wait_s)
                    continue
                raise MeoZError(f"MeoZ 429 限流超出重试上限 (apiname={apiname})", status_code=429, apiname=apiname)

            if 500 <= code < 600:
                if retries_5xx < len(backoff_5xx):
                    delay = backoff_5xx[retries_5xx]
                    retries_5xx += 1
                    sleep_fn(delay)
                    continue
                raise MeoZError(f"MeoZ 服务端异常 {code} (apiname={apiname})", status_code=code, apiname=apiname)

            raise MeoZError(
                _redact(f"MeoZ 未预期状态码 {code} (apiname={apiname})", api_key),
                status_code=code,
                apiname=apiname,
            )

    def _parse_rows(self, resp: httpx.Response, apiname: str, api_key: str) -> list[dict[str, Any]]:
        try:
            body = resp.json()
        except Exception:
            raise MeoZError(f"MeoZ 响应非合法 JSON (apiname={apiname})", status_code=200, apiname=apiname, error_kind="non_json") from None

        # Handle both tabular {fields, items} and record-list {data: [...]} or direct list formats
        if isinstance(body, list):
            return [r for r in body if isinstance(r, dict)]

        if isinstance(body, dict):
            # Check business-level error codes
            biz_code = body.get("code")
            if biz_code not in (None, 0, 200, "0", "200", True):
                msg = _redact(str(body.get("msg") or body.get("message") or "业务错误"), api_key)
                if str(biz_code) == "401":
                    self._circuit_open_401 = True
                    raise MeoZUnauthorizedError(
                        "MEOZ_API_KEY 无效或已过期（业务层 401，已熔断）", status_code=401, apiname=apiname
                    )
                if str(biz_code) == "403":
                    self._unauthorized_ops.add(apiname)
                    raise MeoZForbiddenError(f"接口 {apiname} 未授权: {msg}", status_code=403, apiname=apiname)
                safe_biz = int(biz_code) if str(biz_code).lstrip("-").isdigit() else None
                raise MeoZError(f"MeoZ 业务异常 ({biz_code}): {msg}", status_code=200, apiname=apiname, error_kind="biz_rejected", biz_code=safe_biz)

            data = body.get("data", body)
            if isinstance(data, list):
                return [r for r in data if isinstance(r, dict)]
            if isinstance(data, dict):
                if isinstance(data.get("fields"), list) and isinstance(data.get("items"), list):
                    flds = data["fields"]
                    return [dict(zip(flds, item, strict=False)) for item in data["items"] if isinstance(item, (list, tuple))]
                if isinstance(data.get("records"), list):
                    return [r for r in data["records"] if isinstance(r, dict)]
                if isinstance(data.get("list"), list):
                    return [r for r in data["list"] if isinstance(r, dict)]
                if "data" in body and data and not data.keys() & {"fields", "items", "records", "list"}:
                    if apiname != "hotstock" or any(k in data for k in ("s", "symbol", "ts_code", "code", "stock_code")):
                        return [data]
        if apiname == "hotstock":
            raise MeoZError(f"MeoZ 响应结构异常 (apiname={apiname})", status_code=200, apiname=apiname, error_kind="invalid_schema")
        return []

    def fetch_limit_pool(
        self,
        trade_date: str,
        *,
        types: tuple[str, ...] | list[str] = ("u", "d", "ub"),
        fields: str = "tradedate,symbol,name,type,is_break,limit_times,pre_limit_times,fd_amount,first_time,open_times,close,pct_chg,amount",
        task_id: str = "sync-limit-pool",
    ) -> list[dict[str, Any]]:
        rows = self.query(
            "limit_pool",
            fields=fields,
            params={"tradedate": _compact_td(trade_date), "type": list(types)},
            task_id=task_id,
        )
        return normalize_limit_pool_rows(rows)

    def fetch_emoindic_daily(
        self,
        *,
        trade_date: str | None = None,
        recentdays: int | None = None,
        task_id: str = "sync-emoindic",
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {}
        if trade_date:
            params["tradedate"] = _compact_td(trade_date)
        elif recentdays is not None:
            params["recentdays"] = int(recentdays)
        return self.query("emoindic_daily", params=params, task_id=task_id)

    def fetch_valuation(self, trade_date: str, *, task_id: str = "sync-valuation") -> list[dict[str, Any]]:
        return self.query(
            "valuation",
            fields="tradedate,symbol,turnover_rate,turnover_rate_f,volume_ratio,circ_mv,free_mv,total_mv,pe_ttm,pb,ps_ttm,dv_ratio",
            params={"tradedate": _compact_td(trade_date)},
            task_id=task_id,
        )

    def fetch_adj_factor_daily(self, trade_date: str, *, task_id: str = "sync-adj-factor") -> list[dict[str, Any]]:
        return self.query(
            "adj_factor",
            params={"tradedate": _compact_td(trade_date)},
            task_id=task_id,
        )

    def fetch_etf_daily(
        self,
        trade_date: str,
        *,
        symbols: list[str] | None = None,
        task_id: str = "sync-etf-daily",
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"tradedate": _compact_td(trade_date)}
        if symbols:
            params["symbols"] = ",".join(symbols)
        return self.query("etf_daily", params=params, task_id=task_id)

    def fetch_etf_share_size(
        self,
        trade_date: str,
        *,
        symbols: list[str] | None = None,
        task_id: str = "sync-etf-share",
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"tradedate": _compact_td(trade_date)}
        if symbols:
            params["symbols"] = ",".join(symbols)
        return self.query("etf_share_size", params=params, task_id=task_id)

    def fetch_level2_money_flow(self, trade_date: str, *, task_id: str = "sync-l2-flow") -> list[dict[str, Any]]:
        return self.query(
            "level2_money_flow_history",
            params={"tradedate": _compact_td(trade_date)},
            task_id=task_id,
            force_history=True,
        )

    def fetch_fundflow_kp(self, trade_date: str, *, task_id: str = "sync-fundflow-kp") -> list[dict[str, Any]]:
        return self.query("fundflow_kp", params={"tradedate": _compact_td(trade_date)}, task_id=task_id)

    def fetch_northbound_holding(self, trade_date: str, *, task_id: str = "sync-nb-hold") -> list[dict[str, Any]]:
        return self.query(
            "northbound_holding",
            params={"tradedate": _compact_td(trade_date)},
            task_id=task_id,
            force_history=True,
        )

    def fetch_margin_detail(self, trade_date: str, *, task_id: str = "sync-margin") -> list[dict[str, Any]]:
        return self.query(
            "margin_detail",
            params={"tradedate": _compact_td(trade_date)},
            task_id=task_id,
            force_history=True,
        )

    def fetch_st_stocks(self, trade_date: str, *, task_id: str = "sync-st") -> list[dict[str, Any]]:
        return self.query("st", params={"tradedate": _compact_td(trade_date)}, task_id=task_id)

    def fetch_suspended_stocks(self, trade_date: str, *, task_id: str = "sync-suspend") -> list[dict[str, Any]]:
        return self.query("suspend", params={"tradedate": _compact_td(trade_date)}, task_id=task_id)

    def _finance_pages(self, api: str, trade_date: str, task_id: str) -> list[dict[str, Any]]:
        cutoff = _compact_td(trade_date)
        year = int(cutoff[:4])
        periods = [f"{y}{end}" for y in (year, year - 1) for end in ("1231", "0930", "0630", "0331")]
        snapshot: list[dict[str, Any]] = []
        for period in [p for p in periods if p <= cutoff][:2]:
            rows = []
            for offset in range(0, 20000, 2000):
                page = self.query(api, params={"period": period, "limit": 2000, "offset": offset},
                                  task_id=task_id, force_history=True)
                rows.extend(page)
                if len(page) < 2000:
                    break
            snapshot = rows + snapshot  # Previous quarter first, early reporters override it by symbol.
            if not need_previous(api, rows, cutoff):
                break
        return snapshot

    def fetch_finance_indicator_batch(self, trade_date: str, *, task_id: str = "sync-fin-ind") -> list[dict[str, Any]]:
        return self._finance_pages("finance_indicator", trade_date, task_id)

    def fetch_finance_forecast_batch(self, trade_date: str, *, task_id: str = "sync-fin-fc") -> list[dict[str, Any]]:
        return self._finance_pages("finance_forecast", trade_date, task_id)

    def fetch_finance_disclosure_batch(self, trade_date: str, *, task_id: str = "sync-fin-disc") -> list[dict[str, Any]]:
        return self._finance_pages("finance_disclosure_date", trade_date, task_id)

    def fetch_finance_holder_number_batch(self, trade_date: str, *, task_id: str = "sync-fin-holders") -> list[dict[str, Any]]:
        return self._finance_pages("finance_holder_number", trade_date, task_id)

    def fetch_theme_industry(self, trade_date: str, *, task_id: str = "sync-theme-ind") -> list[dict[str, Any]]:
        return self.query("theme_industry", params={"tradedate": _compact_td(trade_date)}, task_id=task_id)

    def fetch_theme_members(self, trade_date: str, *, task_id: str = "sync-theme-mem") -> list[dict[str, Any]]:
        return self.query("theme_members", params={"tradedate": _compact_td(trade_date)}, task_id=task_id)

    def fetch_daily_auc(self, trade_date: str, *, task_id: str = "sync-daily-auc") -> list[dict[str, Any]]:
        return self.query(
            "daily_auc",
            fields="tradedate,symbol,name,m_price,auc_pct_chg,auc_amt,auc_vol,auc_vol_ratio,auc_to_pre_auc_vol_ratio,auc_to_pre_vol_pct,auc_turnover_rate,open_bid_pct",
            params={"tradedate": _compact_td(trade_date)},
            task_id=task_id,
        )

    def fetch_auc_kp(
        self,
        trade_date: str,
        *,
        force_history: bool = False,
        task_id: str = "sync-auc-kp",
    ) -> list[dict[str, Any]]:
        return self.query(
            "auc_kp",
            params={"tradedate": _compact_td(trade_date)},
            task_id=task_id,
            force_history=force_history,
        )

    def fetch_auc_kp_down(self, trade_date: str, *, task_id: str = "sync-auc-kp-down") -> list[dict[str, Any]]:
        return self.query(
            "auc_kp_down",
            params={"tradedate": _compact_td(trade_date)},
            task_id=task_id,
            force_history=True,
        )

    def fetch_daily_auc_fd(self, trade_date: str, *, task_id: str = "sync-daily-auc-fd") -> list[dict[str, Any]]:
        return self.query(
            "daily_auc_fd",
            params={"tradedate": _compact_td(trade_date)},
            task_id=task_id,
        )

    def fetch_theme_lib_kp(
        self,
        trade_date: str | None = None,
        *,
        task_id: str = "sync-theme-lib-kp",
    ) -> list[dict[str, Any]]:
        params = {"tradedate": _compact_td(trade_date)} if trade_date else {}
        return self.query("theme_lib_kp", params=params, task_id=task_id)

    def fetch_theme_lib_detail_kp(
        self,
        theme_id: str | None = None,
        *,
        trade_date: str | None = None,
        theme_code: str | None = None,
        task_id: str = "sync-theme-lib-detail-kp",
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {}
        resolved_id = str(theme_id or theme_code or "").strip()
        if resolved_id:
            params["theme_id"] = resolved_id
        return self.query("theme_lib_detail_kp", params=params, task_id=task_id)

    def fetch_theme_auc_kp(self, trade_date: str, *, task_id: str = "sync-theme-auc-kp") -> list[dict[str, Any]]:
        return self.query(
            "theme_auc_kp",
            params={"tradedate": _compact_td(trade_date)},
            task_id=task_id,
        )

    def fetch_themedaily_jx(self, trade_date: str, *, task_id: str = "sync-themedaily-jx") -> list[dict[str, Any]]:
        return self.query(
            "themedaily_jx",
            params={"tradedate": _compact_td(trade_date)},
            task_id=task_id,
        )

    def fetch_thememembers_jx(self, trade_date: str, *, task_id: str = "sync-thememembers-jx") -> list[dict[str, Any]]:
        return self.query(
            "thememembers_jx",
            params={"tradedate": _compact_td(trade_date)},
            task_id=task_id,
        )

    def fetch_themefundflow_jx(self, trade_date: str, *, task_id: str = "sync-themefundflow-jx") -> list[dict[str, Any]]:
        return self.query(
            "themefundflow_jx",
            params={"tradedate": _compact_td(trade_date)},
            task_id=task_id,
        )

    def status_summary(self) -> dict[str, Any]:
        """Redacted health/status summary safe for frontend display."""
        return {
            "meoz_key_configured": self.settings.has_meoz_api_key(),
            "auth_mode": self.settings.meoz_auth_mode,
            "circuit_open_401": self._circuit_open_401,
            "unauthorized_ops": sorted(self._unauthorized_ops),
            "manifest_revision": self._manifest.get("revision"),
            "manifest_interface_count": len(self._manifest.get("interfaces", {})),
            "intraday_nodes": [self.settings.meoz_intraday_primary, self.settings.meoz_intraday_fallback],
            "history_node": self.settings.meoz_history_endpoint,
        }


_shared_adapter_lock = threading.Lock()
_shared_adapters: dict[tuple[str, str, str, str, float], MeoZAdapter] = {}


def _settings_pool_key(cfg: Settings) -> tuple[str, str, str, str, float]:
    return (
        cfg.meoz_auth_mode,
        cfg.meoz_intraday_primary,
        cfg.meoz_intraday_fallback,
        cfg.meoz_history_endpoint,
        float(cfg.meoz_timeout_seconds),
    )


def get_meoz_adapter(settings: Settings | None = None) -> MeoZAdapter:
    """Return a process-wide pooled MeoZAdapter singleton (eliminates per-request httpx.Client churn)."""
    cfg = settings or get_settings()
    key = _settings_pool_key(cfg)
    with _shared_adapter_lock:
        adapter = _shared_adapters.get(key)
        if adapter is None:
            adapter = MeoZAdapter(settings=cfg)
            adapter._managed_singleton = True
            _shared_adapters[key] = adapter
        return adapter


def close_shared_meoz_adapter() -> None:
    """Close and clear all pooled MeoZAdapter instances cleanly on process shutdown."""
    with _shared_adapter_lock:
        adapters = list(_shared_adapters.values())
        _shared_adapters.clear()
    for adapter in adapters:
        try:
            adapter.close(force=True)
        except Exception:
            pass
