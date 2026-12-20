"""Batch-scoped connection pool and per-route refusal circuit for auction scoring."""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import certifi
import httpx

from app.domains.copilot.llm_protocols import build_request, parse_reply
from app.domains.copilot.metering import extract_usage_from_response
from app.services.llm_route import as_llm_route
from app.utils.auction_observations import value_of

Route = tuple[str, str, str | None]
LlmJsonCaller = Callable[[str, str, str, str, str, float], Awaitable[dict[str, Any] | None]]


def _extract_json_dict(raw_text: str) -> dict[str, Any] | None:
    txt = str(raw_text or "").strip()
    if not txt:
        return None
    try:
        obj = json.loads(txt)
        return obj if isinstance(obj, dict) else None
    except Exception:
        pass
    m = re.search(r"\{[\s\S]*\}", txt)
    if m:
        try:
            obj = json.loads(m.group(0))
            return obj if isinstance(obj, dict) else None
        except Exception:
            return None
    return None


def route_id(route: Route) -> tuple[str, str, str, bytes]:
    url, model, key = route
    parsed = httpx.URL(url)
    if (parsed.scheme, parsed.port) in {("https", 443), ("http", 80)}:
        parsed = parsed.copy_with(port=None)
    return as_llm_route(route).protocol, str(parsed).rstrip("/"), model, hashlib.sha256((key or "").encode()).digest()


def valid_sample(response, channel):
    if not isinstance(response, dict):
        return False
    if channel == "risk" and "veto" in response:
        veto = response["veto"]
        if not isinstance(veto, bool) and veto not in ("true", "false"):
            return False
    return value_of(response.get("k3_risk" if channel == "risk" else "pro_score")) is not None


@dataclass
class _Circuit:
    refusals: int = 0
    confirmed: bool = False
    temporary: bool = False
    open: bool = False
    probe: asyncio.Lock = field(default_factory=asyncio.Lock)


class AuctionLlmCircuitBreaker:
    def __init__(self, fallback: Route, caller: LlmJsonCaller | None = None):
        self.fallback = fallback
        self.caller = caller
        self.client: httpx.AsyncClient | None = None
        self.slots = asyncio.Semaphore(4)
        self.routes: dict[tuple[str, str, str, bytes], _Circuit] = {}
        self.usage: list[tuple[str, int, int]] = []

    @property
    def temporary(self):
        return any(c.temporary and not c.open for c in self.routes.values())

    @property
    def forbidden(self):
        return any(c.open for c in self.routes.values())

    async def aclose(self):
        if self.client is not None:
            await self.client.aclose()

    async def _post(self, route: Route, sp: str, up: str, temp: float) -> dict | None:
        url, model, key = route
        if self.caller is not None:
            return await self.caller(url, key or "", model, sp, up, temp)
        if self.client is None:
            self.client = httpx.AsyncClient(
                verify=certifi.where(),
                timeout=18.0,
                limits=httpx.Limits(max_connections=8, max_keepalive_connections=6),
            )
        endpoint, headers, payload = build_request(
            route, [{"role":"system", "content":sp},{"role":"user", "content":up}],
            temperature=temp, max_tokens=260,
        )
        resp = await self.client.post(endpoint, headers=headers, json=payload)
        resp.raise_for_status()
        data = resp.json()
        content = parse_reply(as_llm_route(route).protocol, data).content
        if key and key in content:
            return None
        p, c, _ = extract_usage_from_response(
            data, prompt_chars=len(sp) + len(up), completion_chars=len(content)
        )
        self.usage.append((model, p, c))
        return _extract_json_dict(content)

    async def _attempt(self, circuit: _Circuit, route: Route, sp, up, temp):
        for attempt in range(2):
            async with self.slots:
                if circuit.open:
                    return None
                try:
                    result = await self._post(route, sp, up, temp)
                except httpx.HTTPStatusError as exc:
                    code = exc.response.status_code
                    if code in (401, 403):
                        circuit.refusals += 1
                        circuit.confirmed = False
                        circuit.open = circuit.refusals >= 2
                        return None
                    circuit.refusals = 0
                    if code != 429 and code < 500:
                        return None
                except (httpx.TimeoutException, TimeoutError):
                    circuit.refusals = 0
                except httpx.TransportError:
                    circuit.refusals = 0
                    circuit.temporary = True
                    return None
                except Exception:
                    circuit.refusals = 0
                    return None
                else:
                    circuit.refusals = 0
                    circuit.confirmed = not circuit.open
                    return result
            if not attempt and not circuit.open:
                await asyncio.sleep(0.6)
        circuit.temporary = True
        return None

    async def _call(self, route: Route, sp, up, temp):
        state = self.routes.setdefault(route_id(route), _Circuit())
        # Serialize only the first authentication probes. On success all four slots are available.
        if not state.confirmed:
            async with state.probe:
                if not state.confirmed:
                    return await self._attempt(state, route, sp, up, temp)
        return await self._attempt(state, route, sp, up, temp)

    async def request(self, primary: Route, sp: str, up: str, temp: float, routing: dict, channel="pro"):
        if not (primary[2] or self.caller):
            return None
        stats = routing.setdefault("channels", {}).setdefault(channel, {})
        for label, route in (("primary", primary), ("fallback", self.fallback)):
            if label == "fallback":
                if not route[2] or route_id(primary) == route_id(route):
                    return None
                routing["failover"] = True
            result = await self._call(route, sp, up, temp)
            state = self.routes[route_id(route)]
            record = stats.setdefault(label, {"valid": 0})
            record.update(forbidden=state.open, temporary=state.temporary and not state.open)
            if valid_sample(result, channel):
                record["valid"] += 1
            if result is not None or not state.open:
                return result
        return None

    def diagnostics(self, results, pro, risk):
        """Resolve late changes in shared circuits after all in-flight requests have settled."""
        for row in results:
            routing = row["trace_payload"]["model_routing_json"]
            transient = blocked = False
            for channel, primary in (("pro", pro), ("risk", risk)):
                attempts = routing.get("channels", {}).get(channel, {})
                for label, record in attempts.items():
                    route = self.fallback if label == "fallback" else primary
                    state = self.routes[route_id(route)]
                    record.update(forbidden=state.open, temporary=state.temporary and not state.open)
                    transient |= record["temporary"]
                    blocked |= record["forbidden"]
            if row["engine_mode"] == "量化规则视图":
                reason = "temporary" if transient else "gateway_forbidden" if blocked else "no_route"
                row["ai_degraded_reason"] = routing["ai_degraded_reason"] = reason
