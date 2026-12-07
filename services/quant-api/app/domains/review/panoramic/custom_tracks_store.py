"""Zero-DDL Persistence & Strict Validation Store for Dynamic Panoramic Concept Tracks.

Storage Strategy (reuses existing `platform_settings` KV table — zero DDL/migration):
  - Platform-wide shared dynamic tracks: `setting_key = "panoramic_public_tracks"` (Admin RBAC only)
  - Per-user private custom tracks:      `setting_key = "panoramic_user_tracks:<user_id>"` (User-isolated)
"""

from __future__ import annotations

import hashlib
import re
import time
from typing import Any

from fastapi import HTTPException

from app.domains.admin.settings_store import get_setting, set_setting
from app.domains.review.panoramic.anatomy_specs import (
    TRACK_BY_KEY,
    AnatomyPartSpec,
    AnatomyTrackSpec,
)
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float

KEY_PUBLIC_TRACKS = "panoramic_public_tracks"
USER_TRACKS_PREFIX = "panoramic_user_tracks:"
MAX_CUSTOM_TRACKS_PER_SCOPE = 40

VALID_KINDS = {"macro_flow", "geo_map"}
VALID_ACCENTS = ("up", "gold", "optic", "emerald", "purple")


def _user_tracks_key(user_id: str) -> str:
    clean = str(user_id or "").strip()
    if not clean:
        raise HTTPException(status_code=401, detail="请先登录后再管理个人自建题材图谱")
    return f"{USER_TRACKS_PREFIX}{clean}"


def build_a_share_lookup(
    db: DuckDBClient,
    quote_td: str | None = None,
) -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    """Build live lookup maps `(name_to_sym, sym_to_name, code6_to_sym)` from DuckDB master & snapshot."""
    name_to_sym: dict[str, str] = {}
    sym_to_name: dict[str, str] = {}
    code6_to_sym: dict[str, str] = {}

    dir_rows = db.fetchall_dicts("SELECT UPPER(symbol) AS symbol, name FROM stock_directory")
    for r in dir_rows:
        sym = str(r.get("symbol") or "").strip().upper()
        nm = str(r.get("name") or "").strip()
        if not sym or not nm or "ST" in nm.upper() or "退" in nm:
            continue
        sym_to_name[sym] = nm
        name_to_sym[nm] = sym
        code6_to_sym[sym.split(".")[0]] = sym

    td = quote_td or str(db.fetch_scalar("SELECT MAX(trade_date) FROM screener_daily_snapshot") or "")[:10]
    if td:
        snap_rows = db.fetchall_dicts(
            "SELECT UPPER(symbol) AS symbol, name FROM screener_daily_snapshot WHERE trade_date = ?",
            [td],
        )
        for r in snap_rows:
            sym = str(r.get("symbol") or "").strip().upper()
            nm = str(r.get("name") or "").strip()
            if not sym or not nm or "ST" in nm.upper() or "退" in nm:
                continue
            sym_to_name[sym] = nm
            name_to_sym[nm] = sym
            code6_to_sym[sym.split(".")[0]] = sym

    return name_to_sym, sym_to_name, code6_to_sym


def resolve_verified_symbol(
    raw_symbol: str,
    raw_name: str,
    name_to_sym: dict[str, str],
    sym_to_name: dict[str, str],
    code6_to_sym: dict[str, str],
) -> tuple[str, str] | None:
    """Resolve an AI or user stock entry to an exact verified `(symbol, live_name)`.

    Name-first matching eliminates common LLM digit-typo hallucinations (e.g. writing 688488 for 三未信安).
    """
    nm = str(raw_name or "").strip()
    sym = str(raw_symbol or "").strip().upper()

    if nm:
        if nm in name_to_sym:
            s = name_to_sym[nm]
            return s, sym_to_name.get(s, nm)
        # Try stripping suffix like "-U" / "-W" / "股份" mismatch only for exact prefix >= 3 chars
        clean_nm = nm.replace(" ", "")
        if clean_nm in name_to_sym:
            s = name_to_sym[clean_nm]
            return s, sym_to_name.get(s, clean_nm)
        for cand_nm, cand_sym in name_to_sym.items():
            if cand_nm.startswith(clean_nm) and len(clean_nm) >= 3:
                return cand_sym, cand_nm

    if sym:
        if sym in sym_to_name:
            return sym, sym_to_name[sym]
        digits = re.sub(r"\D", "", sym)
        if len(digits) == 6 and digits in code6_to_sym:
            s = code6_to_sym[digits]
            return s, sym_to_name.get(s, s)

    return None


def make_custom_track_key(name: str, *, prefix: str = "custom") -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:14]
    digest = hashlib.sha1(f"{name}:{time.time_ns()}".encode()).hexdigest()[:8]
    return f"{prefix}_{slug}_{digest}" if slug else f"{prefix}_{digest}"


def sanitize_track_dict(
    db: DuckDBClient,
    raw: dict[str, Any],
    *,
    force_key: str | None = None,
    quote_td: str | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """Validate & normalize a custom panoramic track payload, strictly verifying all stock symbols."""
    name = str(raw.get("name") or "").strip()[:36]
    if not name:
        raise HTTPException(status_code=400, detail="请填写题材图谱名称")

    short_name = str(raw.get("short_name") or name[:6]).strip()[:10] or name[:6]
    kind = str(raw.get("kind") or "macro_flow").strip()
    if kind not in VALID_KINDS:
        kind = "macro_flow"

    raw_key = str(force_key or raw.get("track_key") or "").strip()
    if not raw_key or raw_key in TRACK_BY_KEY or not re.fullmatch(r"[a-z0-9_]{3,40}", raw_key):
        raw_key = make_custom_track_key(name)

    subtitle = str(raw.get("subtitle") or f"{name}核心受益环节与实盘高低位轮动图谱").strip()[:120]
    unit_cost_ref = str(raw.get("unit_cost_ref") or "动态新题材 · 实盘标的聚合追踪").strip()[:48]
    causal_root = str(raw.get("causal_root") or name).strip()[:40]
    causal_root_sub = str(raw.get("causal_root_sub") or subtitle).strip()[:80]

    geo_origin_raw = raw.get("geo_origin")
    geo_origin: list[Any] | None = None
    if kind == "geo_map" and isinstance(geo_origin_raw, dict):
        lon = safe_float(geo_origin_raw.get("lon"), 104.0)
        lat = safe_float(geo_origin_raw.get("lat"), 35.0)
        lbl = str(geo_origin_raw.get("label") or name).strip()[:28]
        geo_origin = [max(-175.0, min(175.0, lon)), max(-60.0, min(75.0, lat)), lbl]
    elif kind == "geo_map":
        geo_origin = [104.0, 35.0, f"{short_name}事件中心"]

    raw_parts = raw.get("parts")
    if not isinstance(raw_parts, list) or len(raw_parts) == 0:
        raise HTTPException(status_code=400, detail="至少需要 1 个细分传导环节")

    name_to_sym, sym_to_name, code6_to_sym = build_a_share_lookup(db, quote_td=quote_td)
    discarded: list[str] = []
    clean_parts: list[dict[str, Any]] = []

    for idx, rp in enumerate(raw_parts[:6]):
        if not isinstance(rp, dict):
            continue
        p_name = str(rp.get("name") or f"细分环节 {idx + 1}").strip()[:24]
        weight = max(5, min(60, int(safe_float(rp.get("cost_share_pct"), round(100 / max(1, len(raw_parts)))))))
        accent = str(rp.get("accent") or VALID_ACCENTS[idx % len(VALID_ACCENTS)])
        if accent not in VALID_ACCENTS:
            accent = VALID_ACCENTS[idx % len(VALID_ACCENTS)]

        raw_stocks = rp.get("core_stocks") or rp.get("stocks") or []
        verified_stocks: list[list[str]] = []
        seen_syms: set[str] = set()
        if isinstance(raw_stocks, list):
            for st in raw_stocks[:10]:
                if isinstance(st, (list, tuple)) and len(st) >= 1:
                    s_code = str(st[0])
                    s_name = ""
                    s_note = str(st[1]) if len(st) > 1 else "相关核心标的"
                elif isinstance(st, dict):
                    s_code = str(st.get("symbol") or st.get("code") or "")
                    s_name = str(st.get("name") or "")
                    s_note = str(st.get("part_note") or st.get("role") or st.get("note") or "相关核心标的")
                else:
                    continue
                hit = resolve_verified_symbol(s_code, s_name, name_to_sym, sym_to_name, code6_to_sym)
                if not hit:
                    discarded.append(s_name or s_code)
                    continue
                v_sym, _v_nm = hit
                if v_sym in seen_syms:
                    continue
                seen_syms.add(v_sym)
                verified_stocks.append([v_sym, s_note.strip()[:28] or "核心受益标的"])

        y_pos = round(18.0 + idx * (70.0 / max(1, min(6, len(raw_parts)) - 1))) if len(raw_parts) > 1 else 50.0
        part_dict: dict[str, Any] = {
            "part_id": str(rp.get("part_id") or f"{raw_key}_p{idx + 1}")[:40],
            "code": f"{idx + 1:02d}",
            "name": p_name,
            "tier_label": str(rp.get("tier_label") or "受益环节").strip()[:12],
            "cost_share_pct": weight,
            "cost_range_label": str(rp.get("cost_range_label") or f"弹性权重 {weight}%").strip()[:16],
            "hotspot_x": 20.0,
            "hotspot_y": y_pos,
            "callout_side": "left" if idx % 2 == 0 else "right",
            "callout_y": y_pos,
            "accent": accent,
            "barrier_tag": str(rp.get("barrier_tag") or "题材催化").strip()[:18],
            "description": str(rp.get("description") or f"{p_name}直接承接{short_name}催化逻辑。").strip()[:120],
            "causal_bridge": str(rp.get("causal_bridge") or f"{short_name}催化传导").strip()[:36],
            "causal_effect": str(rp.get("causal_effect") or f"{p_name}弹性放大").strip()[:36],
            "core_stocks": verified_stocks,
        }
        if kind == "geo_map":
            part_dict["geo_lon"] = max(-175.0, min(175.0, safe_float(rp.get("geo_lon"), 112.0 - idx * 14.0)))
            part_dict["geo_lat"] = max(-55.0, min(70.0, safe_float(rp.get("geo_lat"), 32.0 - idx * 5.0)))
            part_dict["geo_region"] = str(rp.get("geo_region") or p_name).strip()[:28]
        clean_parts.append(part_dict)

    if not clean_parts:
        raise HTTPException(status_code=400, detail="未能解析出有效细分环节")

    raw_kws = raw.get("match_keywords")
    if isinstance(raw_kws, list) and raw_kws:
        kws = [str(k).strip()[:16] for k in raw_kws if str(k).strip()][:10]
    else:
        kws = list(dict.fromkeys([name, short_name]))

    normalized = {
        "track_key": raw_key,
        "name": name,
        "short_name": short_name,
        "kind": kind,
        "category_label": "地理与事件地图" if kind == "geo_map" else "宏观与热门题材",
        "weight_label": "事件传导弹性权重参考" if kind == "geo_map" else "题材催化弹性权重参考",
        "subtitle": subtitle,
        "unit_cost_ref": unit_cost_ref,
        "match_keywords": kws,
        "geo_origin": geo_origin,
        "causal_root": causal_root,
        "causal_root_sub": causal_root_sub,
        "parts": clean_parts,
    }
    return normalized, discarded


def dict_to_track_spec(raw: dict[str, Any]) -> AnatomyTrackSpec | None:
    """Convert a persisted JSON dict back into an `AnatomyTrackSpec` dataclass."""
    try:
        geo_o = raw.get("geo_origin")
        geo_origin = (
            (float(geo_o[0]), float(geo_o[1]), str(geo_o[2]))
            if isinstance(geo_o, (list, tuple)) and len(geo_o) == 3
            else None
        )
        parts = tuple(
            AnatomyPartSpec(
                part_id=str(p["part_id"]),
                code=str(p["code"]),
                name=str(p["name"]),
                tier_label=str(p.get("tier_label") or "受益环节"),
                cost_share_pct=int(p.get("cost_share_pct") or 20),
                cost_range_label=str(p.get("cost_range_label") or "权重参考"),
                hotspot_x=float(p.get("hotspot_x", 20.0)),
                hotspot_y=float(p.get("hotspot_y", 50.0)),
                callout_side=str(p.get("callout_side") or "left"),
                callout_y=float(p.get("callout_y", 50.0)),
                accent=str(p.get("accent") or "optic"),
                barrier_tag=str(p.get("barrier_tag") or "题材催化"),
                description=str(p.get("description") or ""),
                core_stocks=tuple((str(s[0]).upper(), str(s[1])) for s in (p.get("core_stocks") or []) if len(s) >= 2),
                geo_lon=float(p["geo_lon"]) if p.get("geo_lon") is not None else None,
                geo_lat=float(p["geo_lat"]) if p.get("geo_lat") is not None else None,
                geo_region=str(p.get("geo_region") or ""),
                causal_bridge=str(p.get("causal_bridge") or ""),
                causal_effect=str(p.get("causal_effect") or ""),
            )
            for p in (raw.get("parts") or [])
        )
        if not parts:
            return None
        return AnatomyTrackSpec(
            track_key=str(raw["track_key"]),
            name=str(raw["name"]),
            short_name=str(raw.get("short_name") or raw["name"][:6]),
            subtitle=str(raw.get("subtitle") or ""),
            unit_cost_ref=str(raw.get("unit_cost_ref") or ""),
            match_keywords=tuple(str(k) for k in (raw.get("match_keywords") or [raw["name"]])),
            parts=parts,
            kind=str(raw.get("kind") or "macro_flow"),
            category_label=str(raw.get("category_label") or "宏观与热门题材"),
            weight_label=str(raw.get("weight_label") or "题材催化弹性权重参考"),
            geo_origin=geo_origin,
            causal_root=str(raw.get("causal_root") or raw["name"]),
            causal_root_sub=str(raw.get("causal_root_sub") or ""),
        )
    except Exception:
        return None


def _read_list(db: DuckDBClient, key: str) -> list[dict[str, Any]]:
    raw = get_setting(db, key, [])
    return [x for x in raw if isinstance(x, dict)] if isinstance(raw, list) else []


def load_dynamic_tracks(
    db: DuckDBClient,
    user_id: str | None = None,
) -> tuple[list[tuple[AnatomyTrackSpec, str]], dict[str, dict[str, Any]]]:
    """Return `([(spec, source)], raw_by_key)` for platform-public + user-private tracks."""
    items: list[tuple[AnatomyTrackSpec, str]] = []
    raw_by_key: dict[str, dict[str, Any]] = {}

    for d in _read_list(db, KEY_PUBLIC_TRACKS):
        spec = dict_to_track_spec(d)
        if spec and spec.track_key not in TRACK_BY_KEY and spec.track_key not in raw_by_key:
            items.append((spec, "public"))
            raw_by_key[spec.track_key] = d

    if user_id:
        for d in _read_list(db, _user_tracks_key(user_id)):
            spec = dict_to_track_spec(d)
            if spec and spec.track_key not in TRACK_BY_KEY and spec.track_key not in raw_by_key:
                items.append((spec, "user"))
                raw_by_key[spec.track_key] = d

    return items, raw_by_key


def save_user_track(
    db: DuckDBClient,
    user_id: str,
    raw: dict[str, Any],
) -> tuple[dict[str, Any], list[str]]:
    """Upsert a verified private dynamic track into the logged-in user's isolated namespace."""
    key = _user_tracks_key(user_id)
    cleaned, discarded = sanitize_track_dict(db, raw)
    existing = _read_list(db, key)
    filtered = [x for x in existing if x.get("track_key") != cleaned["track_key"]]
    if len(filtered) >= MAX_CUSTOM_TRACKS_PER_SCOPE:
        raise HTTPException(status_code=400, detail=f"个人自建题材最多保存 {MAX_CUSTOM_TRACKS_PER_SCOPE} 条，请先清理旧图谱")
    filtered.insert(0, cleaned)
    set_setting(db, key, filtered, updated_by=user_id)
    return cleaned, discarded


def delete_user_track(db: DuckDBClient, user_id: str, track_key: str) -> bool:
    key = _user_tracks_key(user_id)
    existing = _read_list(db, key)
    kept = [x for x in existing if x.get("track_key") != track_key]
    if len(kept) == len(existing):
        return False
    set_setting(db, key, kept, updated_by=user_id)
    return True


def publish_public_track(
    db: DuckDBClient,
    admin_user_id: str,
    raw: dict[str, Any],
) -> tuple[dict[str, Any], list[str]]:
    """Admin-only promotion of a verified dynamic track into the platform-wide shared catalog."""
    cleaned, discarded = sanitize_track_dict(db, raw)
    existing = _read_list(db, KEY_PUBLIC_TRACKS)
    filtered = [x for x in existing if x.get("track_key") != cleaned["track_key"]]
    if len(filtered) >= MAX_CUSTOM_TRACKS_PER_SCOPE:
        raise HTTPException(status_code=400, detail=f"全站动态公共图谱上限为 {MAX_CUSTOM_TRACKS_PER_SCOPE} 条")
    filtered.insert(0, cleaned)
    set_setting(db, KEY_PUBLIC_TRACKS, filtered, updated_by=admin_user_id)
    return cleaned, discarded


def delete_public_track(db: DuckDBClient, admin_user_id: str, track_key: str) -> bool:
    existing = _read_list(db, KEY_PUBLIC_TRACKS)
    kept = [x for x in existing if x.get("track_key") != track_key]
    if len(kept) == len(existing):
        return False
    set_setting(db, KEY_PUBLIC_TRACKS, kept, updated_by=admin_user_id)
    return True
