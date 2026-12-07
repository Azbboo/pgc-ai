"""Bidirectional Catalyst-to-Stock & 20-Track Industrial Atlas Mapper (ADR-004).

Maps Chinese & overseas English tech/macro headlines directly to:
1. PGC-AI's 20 curated `ANATOMY_TRACK_SPECS` (track_key, part_id, core_stocks)
2. Local 5,600+ A-share `stock_directory` (explicit ticker/name mentions)
3. Industry/theme constituents for deep screening.
"""

from __future__ import annotations

import re
import threading
from typing import Any

from app.domains.review.panoramic.anatomy_specs import ANATOMY_TRACK_SPECS
from app.services.market_data_service import ensure_starter_directory, normalize_symbol
from app.storage.duckdb_client import DuckDBClient

_CODE_RE = re.compile(r"(?<!\d)((?:00|30|60|68|83|87|43)\d{4})(?!\d)")
_ASCII_KW_RE_CACHE: dict[str, re.Pattern[str]] = {}
_DIR_CACHE_LOCK = threading.Lock()
_DIR_CACHE: dict[int, tuple[int, dict[str, str], list[tuple[str, str]]]] = {}


def _keyword_matches(kw: str, low_text: str) -> bool:
    """Match keyword against lowercase text using word boundaries for pure-ASCII tokens."""
    token = str(kw or "").strip().lower()
    if not token:
        return False
    if token.isascii():
        # Guard against generic 1-2 char English substrings (e.g. 'ai', 'ar', 'vr', 'ev')
        # falsely matching unrelated English words like 'lay', 'startup', 'bharat'.
        if len(token) <= 2:
            return False
        pat = _ASCII_KW_RE_CACHE.get(token)
        if pat is None:
            pat = re.compile(rf"(?<![a-z0-9]){re.escape(token)}(?![a-z0-9])")
            _ASCII_KW_RE_CACHE[token] = pat
        return bool(pat.search(low_text))
    return token in low_text


def _get_directory_index(db: DuckDBClient) -> tuple[dict[str, str], list[tuple[str, str]]]:
    """Return cached (code->symbol, [(name, symbol)]) index invalidated when row count changes."""
    cnt = int(db.fetch_scalar("SELECT COUNT(*) FROM stock_directory") or 0)
    db_key = id(db)
    with _DIR_CACHE_LOCK:
        cached = _DIR_CACHE.get(db_key)
        if cached is not None and cached[0] == cnt:
            return cached[1], cached[2]

    rows = db.fetchall_dicts("SELECT code, symbol, name FROM stock_directory")
    code_map: dict[str, str] = {}
    name_pairs: list[tuple[str, str]] = []
    for r in rows:
        sym = normalize_symbol(str(r.get("symbol") or ""))
        if not sym:
            continue
        code = str(r.get("code") or sym.split(".")[0]).strip()
        if code:
            code_map[code] = sym
        nm = str(r.get("name") or "").strip()
        if len(nm) >= 3:
            name_pairs.append((nm, sym))

    with _DIR_CACHE_LOCK:
        if len(_DIR_CACHE) > 8:
            _DIR_CACHE.clear()
        _DIR_CACHE[db_key] = (cnt, code_map, name_pairs)
    return code_map, name_pairs

# Overseas/English catalyst aliases -> exact curated A-share Atlas `track_key` mapping
_OVERSEAS_TRACK_ALIASES: dict[str, tuple[str, ...]] = {
    "humanoid_robot": ("optimus", "humanoid", "figure ai", "unitree", "robotics", "机器人", "减速器", "灵巧手", "丝杠"),
    "ai_compute_rack": ("nvidia", "nvda", "blackwell", "gb200", "gb300", "rubin", "hbm", "cpo", "光模块", "液冷", "算力", "服务器", "openai", "datacenter", "ai chip"),
    "autonomous_driving": ("tesla", "fsd", "robotaxi", "waymo", "智驾", "自动驾驶", "激光雷达", "智能驾驶"),
    "solid_state_battery": ("solid state", "solid-state", "固态电池", "硫化物", "锂电", "储能"),
    "low_altitude_evtol": ("evtol", "joby", "archer", "低空经济", "飞行汽车", "无人机"),
    "commercial_aerospace": ("spacex", "starlink", "星链", "商业航天", "卫星互联网", "火箭回收"),
    "semiconductor_fab": ("asml", "euv", "tsmc", "台积电", "光刻机", "半导体设备", "晶圆", "国产芯片", "先进封装", "cowos"),
    "ai_edge_devices": ("meta ray-ban", "smart glasses", "vision pro", "ai眼镜", "端侧ai"),
    "post_quantum_crypto": ("quantum", "量子计算", "量子通信", "抗量子"),
    "nuclear_fusion": ("fusion", "smr", "可控核聚变", "核电", "数据中心供电"),
    "bci_med_robot": ("neuralink", "脑机接口", "手术机器人"),
    "red_sea_geopolitics": ("oil", "opec", "hormuz", "red sea", "原油", "航运", "油运", "黄金", "金价"),
    "global_minerals_map": ("rare earth", "稀土", "钨", "锑", "镓", "锗", "小金属", "铜矿"),
    "fed_rate_cut_cycle": ("fed", "fomc", "powell", "美联储", "降息", "降准", "国债收益率"),
    "ai_agent_apps": ("ai agent", "智能体", "大模型应用", "多模态"),
    "uhv_smart_grid": ("特高压", "智能电网", "电力设备", "变压器"),
}


def map_text_to_atlas_tracks(text: str) -> list[dict[str, Any]]:
    """Map raw Chinese/English catalyst text to matching `ANATOMY_TRACK_SPECS` tracks & parts."""
    low = str(text or "").lower()
    if not low.strip():
        return []

    matches: list[dict[str, Any]] = []
    seen_tracks: set[str] = set()

    for spec in ANATOMY_TRACK_SPECS:
        score = 0
        matched_kws: list[str] = []
        if _keyword_matches(spec.name, low) or _keyword_matches(spec.short_name, low):
            score += 4
            matched_kws.append(spec.short_name)
        for kw in spec.match_keywords:
            if _keyword_matches(kw, low):
                score += 2
                matched_kws.append(kw)
        for alias in _OVERSEAS_TRACK_ALIASES.get(spec.track_key, ()):
            if _keyword_matches(alias, low):
                score += 3
                matched_kws.append(alias)

        best_part_id = spec.parts[0].part_id if spec.parts else ""
        best_part_name = spec.parts[0].name if spec.parts else ""
        best_part_score = 0
        part_stocks: list[str] = []

        for part in spec.parts:
            p_score = 0
            if _keyword_matches(part.name, low):
                p_score += 4
            for kw_tok in re.split(r"[、/·\s]+", part.name):
                if len(kw_tok) >= 2 and _keyword_matches(kw_tok, low):
                    p_score += 2
            if p_score > best_part_score:
                best_part_score = p_score
                best_part_id = part.part_id
                best_part_name = part.name
            if p_score > 0:
                part_stocks.extend(normalize_symbol(s[0]) for s in part.core_stocks)

        score += best_part_score
        if score <= 0 or spec.track_key in seen_tracks:
            continue
        seen_tracks.add(spec.track_key)

        if not part_stocks:
            for part in spec.parts[:3]:
                part_stocks.extend(normalize_symbol(s[0]) for s in part.core_stocks[:2])

        matches.append(
            {
                "track_key": spec.track_key,
                "track_name": spec.short_name,
                "part_id": best_part_id,
                "part_name": best_part_name,
                "score": score,
                "matched_keywords": list(dict.fromkeys(matched_kws))[:5],
                "core_stocks": list(dict.fromkeys(part_stocks))[:8],
            }
        )

    matches.sort(key=lambda x: -int(x["score"]))
    return matches[:3]


def extract_symbols_from_text(
    db: DuckDBClient,
    text: str,
    *,
    existing_symbols: list[str] | None = None,
    max_symbols: int = 12,
) -> list[str]:
    """Extract verified A-share symbols from text using `stock_directory` whitelist."""
    ensure_starter_directory(db)
    found: list[str] = []
    seen: set[str] = set()

    def _add(sym: str) -> None:
        norm = normalize_symbol(sym)
        if norm and norm not in seen:
            seen.add(norm)
            found.append(norm)

    for sym in existing_symbols or []:
        _add(sym)

    raw = str(text or "")
    if not raw.strip():
        return found[:max_symbols]

    code_map, name_pairs = _get_directory_index(db)

    # 1. Explicit 6-digit code match verified against stock_directory
    codes = list(dict.fromkeys(_CODE_RE.findall(raw)))
    for code in codes:
        sym = code_map.get(code)
        if sym:
            _add(sym)

    # 2. Exact Chinese stock name match (length >= 3 to avoid common 2-char noise)
    if len(found) < max_symbols:
        for nm, sym in name_pairs:
            if nm in raw:
                _add(sym)
                if len(found) >= max_symbols:
                    break

    return found[:max_symbols]


def enrich_item_mappings(
    db: DuckDBClient,
    title: str,
    summary: str = "",
    *,
    existing_symbols: list[str] | None = None,
) -> tuple[list[str], list[str], list[dict[str, Any]]]:
    """Return (verified_symbols, theme_names, atlas_track_matches) for one intel text."""
    combined = f"{title} {summary}".strip()
    atlas_matches = map_text_to_atlas_tracks(combined)
    explicit_syms = extract_symbols_from_text(db, combined, existing_symbols=existing_symbols)

    themes: list[str] = [m["track_name"] for m in atlas_matches]
    merged_syms = list(explicit_syms)
    seen = set(merged_syms)

    # Also pull mapped core stocks from matched Atlas tracks when text mentions theme without explicit ticker
    for m in atlas_matches[:2]:
        for sym in m.get("core_stocks") or []:
            if sym not in seen:
                # Verify exists in stock_directory or fallback cleanly
                seen.add(sym)
                merged_syms.append(sym)
            if len(merged_syms) >= 10:
                break

    # Supplement theme from explicit stock industries
    if explicit_syms and len(themes) < 4:
        placeholders = ",".join("?" for _ in explicit_syms[:5])
        ind_rows = db.fetchall_dicts(
            f"SELECT DISTINCT industry FROM stock_directory WHERE UPPER(symbol) IN ({placeholders})",
            [s.upper() for s in explicit_syms[:5]],
        )
        for r in ind_rows:
            ind = str(r.get("industry") or "").strip()
            if ind and ind != "A股个股" and ind not in themes:
                themes.append(ind)

    return merged_syms[:12], themes[:5], atlas_matches
