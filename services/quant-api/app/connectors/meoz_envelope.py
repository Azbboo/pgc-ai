"""Per-call access to MeoZ response metadata without replacing methods on the shared client."""

from typing import Any

import httpx

from app.connectors.meoz_adapter import MeoZAdapter


class EnvelopeQuery:
    """Use the original query/retry loop with a private receiver for this response only."""

    def __init__(self, pooled: MeoZAdapter, meta: dict[str, Any]) -> None:
        self._pooled = pooled
        self._meta = meta

    def query(self, apiname: str, **kwargs: Any) -> list[dict[str, Any]]:
        return type(self._pooled).query(self, apiname, **kwargs)

    def __getattr__(self, name: str) -> Any:
        # Includes pool settings, service/node selection and existing circuit state.
        return getattr(self._pooled, name)

    def _send_wire_request(self, endpoint: str, payload: Any, key: str) -> httpx.Response:
        response = self._pooled._send_wire_request(endpoint, payload, key)
        if response.status_code == 401:
            # query() would trip a flag on the temporary receiver. Route the real
            # HTTP status through the pool's own business-code breaker instead.
            self._pooled._parse_rows(httpx.Response(401, json={"code": response.status_code}), payload.apiname, key)
        return response

    def _parse_rows(self, response: httpx.Response, api: str, key: str) -> list[dict[str, Any]]:
        rows = self._pooled._parse_rows(response, api, key)
        body = response.json()
        if isinstance(body, dict):
            data = body.get("data")
            self._meta["data_is_null"] = "data" in body and data is None
            if isinstance(data, dict):
                self._meta["is_stale"] = data.get("is_stale") is True
                if isinstance(data.get("updated_at"), str):
                    self._meta["updated_at"] = data["updated_at"].strip()
        return rows
