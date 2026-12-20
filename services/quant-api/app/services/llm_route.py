"""Tuple-compatible endpoints. Keep transport metadata attached through every hop."""

from __future__ import annotations

from typing import Any, Literal

import httpx

ProtocolName = Literal["openai", "anthropic", "gemini"]
Route = tuple[str, str, str | None]


def normalize_protocol(value: Any) -> ProtocolName:
    value = str(value or "").strip().lower()
    return value if value in ("anthropic", "gemini") else "openai"


class LlmRoute(tuple):
    protocol: ProtocolName
    profile_id: str
    display_name: str

    def __new__(
        cls, base_url: str, model: str, api_key: str | None, protocol="openai", profile_id="", display_name=""
    ):
        obj = super().__new__(cls, (base_url.strip().rstrip("/"), model.strip(), api_key))
        object.__setattr__(obj, "protocol", normalize_protocol(protocol))
        object.__setattr__(obj, "profile_id", profile_id)
        object.__setattr__(obj, "display_name", display_name)
        return obj

    def __setattr__(self, name, value):
        raise AttributeError(name)

    def __delattr__(self, name):
        raise AttributeError(name)

    def __getnewargs__(self):
        return (*self, self.protocol, self.profile_id, self.display_name)

    def __repr__(self):
        return f"LlmRoute({self.protocol}, {self.profile_id!r})"


def as_llm_route(route: Route, **overrides) -> LlmRoute:
    if isinstance(route, LlmRoute) and not overrides:
        return route
    return LlmRoute(*route, **{**route_metadata(route), **overrides})


def route_metadata(route: Route) -> dict[str, str]:
    return {
        k: getattr(route, k, default)
        for k, default in (("protocol", "openai"), ("profile_id", ""), ("display_name", ""))
    }


def route_identity(route: Route) -> tuple[str, str, str, str]:
    r = as_llm_route(route)
    return r.protocol, str(httpx.URL(r[0])).rstrip("/"), r[1], r[2] or ""


def delivery_info(route: LlmRoute, original: LlmRoute, requested_label="", reason="") -> dict:
    label = route.display_name or route[1]
    before = (requested_label or original.display_name or original[1]) if reason else ""
    if reason == "原选模型已移除" and not requested_label:
        before = ""
    notice = ""
    if reason:
        prefix = f"原选「{before}」" if before else "原选模型"
        notice = f"{prefix}{reason.removeprefix('原选模型')}，已自动切换至备援模型「{label}」。"
    return dict(
        model=route[1],
        protocol=route.protocol,
        profile_id=route.profile_id,
        model_label=label,
        fallback_used=bool(reason),
        fallback_from_label=before,
        fallback_reason_cn=reason,
        fallback_notice=notice,
    )
