"""Batch-scoped connection pool and per-route refusal circuit for auction scoring."""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import certifi
import httpx

from app.domains.copilot.metering import extract_usage_from_response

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


@dataclass
class _Circuit:
    refusals: int = 0
    confirmed: bool = False
    probe: asyncio.Lock = field(default_factory=asyncio.Lock)

    @property
    def open(self) -> bool:
        return self.refusals >= 2


class AuctionLlmCircuitBreaker:
    def __init__(self, fallback: Route, caller: LlmJsonCaller | None = None):
        self.fallback = fallback
        self.caller = caller
        self.client: httpx.AsyncClient | None = None
        self.slots = asyncio.Semaphore(4)
        self.routes: dict[Route, _Circuit] = {}
        self.usage: list[tuple[int, int]] = []
        self.temporary = False
        self.forbidden = False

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
        resp = await self.client.post(
            f"{url.rstrip('/')}/chat/completions",
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            json={
                "model": model,
                "messages": [{"role": "system", "content": sp}, {"role": "user", "content": up}],
                "temperature": temp,
                "max_tokens": 260,
            },
        )
        resp.raise_for_status()
        data = resp.json()
        content = str(((data.get("choices") or [{}])[0].get("message") or {}).get("content") or "")
        p, c, _ = extract_usage_from_response(
            data, prompt_chars=len(sp) + len(up), completion_chars=len(content)
        )
        self.usage.append((p, c))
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
                        return None
                    if not circuit.open:
                        circuit.refusals = 0
                    if code != 429 and code < 500:
                        return None
                except (httpx.TimeoutException, TimeoutError):
                    pass
                except httpx.TransportError:
                    self.temporary = True
                    return None
                except Exception:
                    return None
                else:
                    if not circuit.open:
                        circuit.refusals = 0
                        circuit.confirmed = True
                    return result
            if not attempt and not circuit.open:
                await asyncio.sleep(0.6)
        self.temporary = True
        return None

    async def _call(self, route: Route, sp, up, temp):
        state = self.routes.setdefault(route, _Circuit())
        # Serialize only the first authentication probes. On success all four slots are available.
        if not state.confirmed:
            async with state.probe:
                if not state.confirmed:
                    return await self._attempt(state, route, sp, up, temp)
        return await self._attempt(state, route, sp, up, temp)

    async def request(self, primary: Route, sp: str, up: str, temp: float, routing: dict):
        if not (primary[2] or self.caller):
            return None
        result = await self._call(primary, sp, up, temp)
        if result is not None or not self.routes[primary].open:
            return result
        if self.fallback[2] and self.fallback != primary:
            routing["failover"] = True
            result = await self._call(self.fallback, sp, up, temp)
            if not self.routes[self.fallback].open:
                return result
        self.forbidden = True
        return None
