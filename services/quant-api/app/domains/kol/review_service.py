"""KOL stock review aggregation, on-demand single-flight refresh & AI school fallback."""

from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import certifi
import httpx
from fastapi import Request

from app.auth.security import AuthUser
from app.config import Settings, get_settings
from app.connectors.kol_forum_sources import fetch_public_stock_posts
from app.domains.admin.ai_usage_service import record_ai_usage_event
from app.domains.copilot.service import enforce_copilot_quota
from app.domains.intel.baseline_seed import _latest_db_trade_date
from app.domains.intel.clip_parser import _extract_json_block
from app.domains.intel.dossier_service import get_stock_intel_dossier
from app.domains.kol.collector_service import _build_crowding_obj, ingest_kol_posts
from app.domains.kol.repository import (
    compute_review_content_hash,
    count_real_reviews_for_date,
    get_scorecards_map,
    insert_review_if_new,
    list_authors,
    list_stock_reviews,
)
from app.domains.kol.seed_authors import ensure_seed_kol_authors
from app.engines.intel_crosscheck import evaluate_clip_mention
from app.infra.redis_client import get_redis_runtime
from app.services.agent_service import _build_stock_grounding_context, _resolve_llm_effective
from app.services.market_data_service import normalize_symbol
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float

CN_TZ = ZoneInfo("Asia/Shanghai")
ONDEMAND_CACHE_TTL_SEC = 7200
COMPLIANCE_DISCLAIMER = "以上观点汇总自公开社区讨论或基于公开行情生成的流派推演，仅作复盘参考，不构成任何投资建议。"

_PERSONAS_PATH = Path(__file__).resolve().parents[1] / "trading_agent" / "personas_artifact.json"


def _ondemand_cache_key(symbol: str) -> str:
    return f"pgc:kol:stock:{normalize_symbol(symbol)}:ondemand"


def _load_school_personas() -> list[dict[str, Any]]:
    try:
        raw = json.loads(_PERSONAS_PATH.read_text(encoding="utf-8"))
        items = raw.get("personas") if isinstance(raw, dict) else []
        if isinstance(items, list) and items:
            return [p for p in items if isinstance(p, dict)]
    except Exception:
        pass
    return [
        {
            "persona_id": "emotion_cycle",
            "display_name": "情绪周期派",
            "archetype_label": "情绪择时与预期差",
        },
        {
            "persona_id": "leader_relay",
            "display_name": "龙头接力与复利派",
            "archetype_label": "核心识别与机械兑现",
        },
        {
            "persona_id": "dip_anti_nuke",
            "display_name": "分歧低吸与反核派",
            "archetype_label": "放量承接与防接飞刀",
        },
    ]


def _consensus_label(counts: dict[str, int], total: int) -> str:
    if total == 0:
        return "暂无当日公开观点"
    bullish = counts["bull"] + counts["pullback"]
    if counts["bear"] > bullish and counts["bear"] >= 1:
        return "偏谨慎防守"
    if counts["bull"] >= max(counts["pullback"], counts["diverge"], counts["bear"]) and counts["bull"] >= 1:
        return "多数偏积极看多"
    if counts["pullback"] >= max(counts["bull"], counts["diverge"], counts["bear"]) and counts["pullback"] >= 1:
        return "偏向分歧低吸观察"
    return "多空观点存在分歧"


def get_stock_kol_reviews(
    db: DuckDBClient,
    symbol: str,
    *,
    days: int = 7,
    include_ai: bool = True,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Assemble persisted real & AI-simulated KOL reviews + author scorecards for one stock."""
    ensure_seed_kol_authors(db)
    sym = normalize_symbol(symbol)
    code = sym.split(".")[0]
    dir_row = db.fetchone_dict(
        "SELECT name FROM stock_directory WHERE UPPER(symbol) = ? OR code = ? LIMIT 1",
        [sym, code],
    )
    stock_name = str(dir_row["name"]) if dir_row else code

    anchor_td = _latest_db_trade_date(db, settings) or datetime.now(CN_TZ).date().isoformat()
    rows = list_stock_reviews(db, sym, days=days, include_ai=include_ai, limit=24, anchor_date=anchor_td)
    score_map = get_scorecards_map(db)
    authors_list = list_authors(db, active_only=False)
    author_meta = {str(a["author_id"]): a for a in authors_list}

    counts = {"bull": 0, "pullback": 0, "diverge": 0, "bear": 0}
    real_count = 0
    ai_count = 0
    enriched: list[dict[str, Any]] = []

    for r in rows:
        st = str(r.get("stance") or "DIVERGE").upper()
        if st == "BULL":
            counts["bull"] += 1
        elif st == "PULLBACK":
            counts["pullback"] += 1
        elif st == "BEAR":
            counts["bear"] += 1
        else:
            counts["diverge"] += 1

        is_ai = bool(r.get("is_ai_simulated", False))
        if is_ai:
            ai_count += 1
        else:
            real_count += 1

        aid = str(r.get("author_id") or "")
        sc = score_map.get(aid)
        meta = author_meta.get(aid)
        enriched.append(
            {
                "review_id": r["review_id"],
                "trade_date": r["trade_date"],
                "symbol": r["symbol"],
                "stock_name": r.get("stock_name") or stock_name,
                "author_id": r.get("author_id"),
                "author_name": r["author_name"],
                "author_tier": r["author_tier"],
                "school_tag": str(meta.get("school_tag") or "") if meta else ("流派模型推演" if is_ai else ""),
                "source_platform": r["source_platform"],
                "source_url": r.get("source_url") or "",
                "published_at": r["published_at"],
                "stance": st,
                "summary_text": r["summary_text"],
                "key_levels_text": r.get("key_levels_text") or "",
                "is_ai_simulated": is_ai,
                "crosscheck_grade": r.get("crosscheck_grade") or "",
                "crosscheck_note": r.get("crosscheck_note") or "",
                "entry_close": r.get("entry_close"),
                "t1_close_pct": r.get("t1_close_pct"),
                "t3_close_pct": r.get("t3_close_pct"),
                "outcome_status": r.get("outcome_status") or "PENDING",
                "scorecard": {
                    "verified_calls": int(sc.get("verified_calls") or 0),
                    "t1_win_rate": safe_float(sc.get("t1_win_rate"), 0.0),
                    "t1_avg_pct": safe_float(sc.get("t1_avg_pct"), 0.0),
                    "noodle_rate": safe_float(sc.get("noodle_rate"), 0.0),
                    "reliability_tag": str(sc.get("reliability_tag") or "样本积累中"),
                }
                if sc
                else None,
            }
        )

    eff_settings = settings or get_settings()
    rt = get_redis_runtime(eff_settings)
    cached_marker = rt.get_json(_ondemand_cache_key(sym))
    return {
        "symbol": sym,
        "stock_name": stock_name,
        "consensus": {
            **counts,
            "real_count": real_count,
            "ai_count": ai_count,
            "total": real_count + ai_count,
            "summary_label": _consensus_label(counts, real_count + ai_count),
        },
        "reviews": enriched,
        "ondemand_cached": cached_marker is not None,
        "disclaimer": COMPLIANCE_DISCLAIMER,
    }


def _synthesize_ai_school_offline(
    sym: str,
    stock_name: str,
    dossier: dict[str, Any],
    personas: list[dict[str, Any]],
) -> list[dict[str, str]]:
    """Deterministic pure-Chinese AI school perspective cards when zero real posts exist."""
    price = safe_float(dossier.get("price"), 0.0)
    pct = safe_float(dossier.get("pct_chg"), 0.0)
    boards = int(dossier.get("boards") or 0)
    crowd = dossier.get("crowding") or {}
    crowd_score = int(crowd.get("crowd_score") or 20)
    anom = dossier.get("anomaly") or {}
    anom_risk = str(anom.get("risk_level") or "SAFE")
    lhb_latest = (dossier.get("lhb") or {}).get("latest") or {}
    lhb_profile = str(lhb_latest.get("seat_profile") or "")

    selected: list[dict[str, Any]] = []
    target_ids = ("emotion_cycle", "leader_relay", "dip_anti_nuke", "capacity_trend")
    by_id = {str(p.get("persona_id") or ""): p for p in personas}
    for pid in target_ids:
        if pid in by_id:
            selected.append(by_id[pid])
        if len(selected) >= 3:
            break
    if not selected:
        selected = personas[:3]

    views: list[dict[str, str]] = []
    for p in selected:
        pid = str(p.get("persona_id") or "")
        pname = str(p.get("display_name") or "交易流派视角")
        if pid == "emotion_cycle":
            if anom_risk == "DANGER" or crowd_score >= 78:
                stance = "BEAR"
                summary = (
                    f"{stock_name}当前拥挤度偏高（{crowd_score}分）且逼近敏感位，情绪周期视角提示一致兑现风险，宜控仓防核按钮。"
                )
                levels = "次日竞价承接 / 严防高开回落"
            elif boards >= 1 and pct >= 5.0:
                stance = "BULL"
                summary = (
                    f"{stock_name}今日涨停{boards}板（{pct:+.2f}%），留意次日集合竞价是否落在+1%~+4.5%温和放量超预期区间。"
                )
                levels = "竞价+1%~+4.5%承接 / 分时均价线"
            else:
                stance = "DIVERGE"
                summary = (
                    f"{stock_name}当前涨跌幅{pct:+.2f}%，需结合两市涨停梯队温度确认是否转强，避免孤立杂毛冲动开仓。"
                )
                levels = "5日线支撑 / 早盘量比确认"
        elif pid == "leader_relay":
            if anom_risk == "DANGER" or (boards >= 4 and "拉萨" in lhb_profile):
                stance = "BEAR"
                summary = (
                    f"{stock_name}连板位置较高且筹码承接偏散，龙头接力视角倾向回避高位硬接，防止一致杀跌。"
                )
                levels = "5日线防守位 / 单票仓位控制"
            elif boards >= 2:
                stance = "PULLBACK"
                summary = (
                    f"{stock_name}具备{boards}板辨识度，若次日盘中出现分歧回踩且板块梯队跟风尚在，可重点观察换手承接。"
                )
                levels = "分时均价线 / 前高换手承接"
            else:
                stance = "DIVERGE"
                summary = (
                    f"{stock_name}暂未形成高连板核心带动效应，宜先观察能否放量卡位并带动同板块首板助攻。"
                )
                levels = f"参考价 ¥{price:.2f} / 板块联动强度" if price > 0 else "板块前排带动度"
        else:
            if pct <= -4.5 and boards == 0 and crowd_score < 60:
                stance = "PULLBACK"
                summary = (
                    f"{stock_name}回落{pct:+.2f}%，分歧低吸视角严禁左侧无序接飞刀，必须等待分时止跌放量大单承接后再评估。"
                )
                levels = "10日线止跌确认 / 放量企稳"
            elif boards >= 1 and pct >= 7.0:
                stance = "DIVERGE"
                summary = (
                    f"{stock_name}日内走强至{pct:+.2f}%，当前不宜追高，耐心等待次日回踩分时均价线或5日线缩量分歧再看承接。"
                )
                levels = "5日线回踩 / 均价线承接"
            else:
                stance = "PULLBACK"
                summary = (
                    f"{stock_name}当前量价波动平稳，关注缩量回踩重要均线后的右侧放量转强信号，不及预期及时止损。"
                )
                levels = "5日线 / 右侧放量转强"

        views.append(
            {
                "author_name": f"{pname}（AI推演）",
                "stance": stance,
                "summary_text": summary[:180],
                "key_levels_text": levels[:120],
            }
        )
    return views


async def _try_llm_ai_school_views(
    sym: str,
    stock_name: str,
    dossier: dict[str, Any],
    personas: list[dict[str, Any]],
    settings: Settings,
    *,
    db: DuckDBClient | None = None,
    tech_ctx: dict[str, Any] | None = None,
) -> tuple[list[dict[str, str]] | None, str, str]:
    base_url, model, api_key = _resolve_llm_effective(settings, db=db)
    if not api_key:
        return None, "内置规则流派推演", ""

    tctx = tech_ctx or {}
    anom = dossier.get("anomaly") or {}
    crowd = dossier.get("crowding") or {}
    lhb = dossier.get("lhb") or {}
    lhb_latest = lhb.get("latest") or {}
    pop = dossier.get("popularity") or {}
    cats = [str(c.get("title") or "") for c in (dossier.get("catalysts") or [])[:3] if isinstance(c, dict)]
    fact_obj = {
        "symbol": sym,
        "name": stock_name,
        "industry": dossier.get("industry") or tctx.get("industry") or "A股",
        "price": dossier.get("price"),
        "pct_chg": dossier.get("pct_chg"),
        "boards": dossier.get("boards"),
        "ma": {
            "ma5": tctx.get("ma5"),
            "ma10": tctx.get("ma10"),
            "ma20": tctx.get("ma20"),
            "trend": tctx.get("ma_trend"),
            "vol_mult": tctx.get("volMult"),
            "macd_state": tctx.get("macd_state"),
            "peak_chip_price": tctx.get("peak_chip_price"),
        },
        "popularity": {"best_rank": pop.get("best_rank"), "rank_change": pop.get("rank_change")},
        "crowding": {"label": crowd.get("signal_label"), "score": crowd.get("crowd_score"), "note": crowd.get("verdict_text")},
        "anomaly": {
            "risk_level": anom.get("risk_level") or "SAFE",
            "dev_10d_pct": anom.get("dev_10d_pct"),
            "dev_30d_pct": anom.get("dev_30d_pct"),
            "room_to_trigger_pct": anom.get("room_to_trigger_pct"),
            "t1_safe_cap_price": anom.get("t1_safe_cap_price"),
        },
        "lhb": {
            "seat_profile": lhb_latest.get("seat_profile") or "暂无",
            "net_yi": lhb_latest.get("net_yi"),
            "buy_seats": lhb.get("buy_seats") or [],
            "sell_seats": lhb.get("sell_seats") or [],
        },
        "catalysts": cats,
    }
    prompt = (
        "你是A股多流派推演助手。请基于以下标的完整盘面、均线筹码、龙虎榜席位与异动安全空间事实，生成3条不同交易流派的实战推演观点（每条必须给出明确立场、量化价位条件与反方风险），"
        "严格只返回JSON对象 {\"views\":[{\"author_name\":\"流派名（AI推演）\",\"stance\":\"BULL|PULLBACK|DIVERGE|BEAR\","
        "\"summary_text\":\"140字以内纯股民中文\",\"key_levels_text\":\"关键位或观察点45字内\"}]}。\n"
        f"标的实盘事实：{json.dumps(fact_obj, ensure_ascii=False)}\n"
        f"参考流派：{[p.get('display_name') for p in personas[:4]]}"
    )
    try:
        async with httpx.AsyncClient(timeout=18.0, verify=certifi.where()) as client:
            resp = await client.post(
                f"{base_url}/chat/completions",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={
                    "model": model,
                    "temperature": 0.25,
                    "messages": [{"role": "user", "content": prompt}],
                },
            )
            if resp.status_code != 200:
                return None, "内置规则流派推演", ""
            choices = (resp.json().get("choices") or [])
            if not choices:
                return None, "内置规则流派推演", ""
            parsed = _extract_json_block(str(choices[0].get("message", {}).get("content") or ""))
            raw_views = parsed.get("views") if isinstance(parsed, dict) else None
            if not isinstance(raw_views, list) or not raw_views:
                return None, "内置规则流派推演", ""
            cleaned: list[dict[str, str]] = []
            for v in raw_views[:3]:
                if not isinstance(v, dict):
                    continue
                st = str(v.get("stance") or "DIVERGE").upper()
                if st not in ("BULL", "PULLBACK", "DIVERGE", "BEAR"):
                    st = "DIVERGE"
                name = str(v.get("author_name") or "交易流派（AI推演）")[:48]
                if "AI" not in name:
                    name = f"{name}（AI推演）"
                summary = str(v.get("summary_text") or "").strip()[:180]
                if summary:
                    cleaned.append(
                        {
                            "author_name": name,
                            "stance": st,
                            "summary_text": summary,
                            "key_levels_text": str(v.get("key_levels_text") or "")[:120],
                        }
                    )
            if cleaned:
                return cleaned, f"大模型推演({model})", model
    except Exception:
        pass
    return None, "内置规则流派推演", ""


async def refresh_or_analyze_stock_kol(
    db: DuckDBClient,
    symbol: str,
    *,
    request: Request,
    user: AuthUser,
    settings: Settings,
    force: bool = False,
) -> dict[str, Any]:
    """On-demand cold-stock KOL fetch with 2h global shared cache, Redis single-flight & AI fallback."""
    ensure_seed_kol_authors(db)
    sym = normalize_symbol(symbol)
    rt = get_redis_runtime(settings)
    cache_key = _ondemand_cache_key(sym)
    bypass_cache = bool(force and user.role == "admin")

    if not bypass_cache and rt.get_json(cache_key) is not None:
        payload = get_stock_kol_reviews(db, sym, settings=settings)
        payload["cache_hit"] = True
        payload["quota_consumed"] = False
        return payload

    enforce_copilot_quota(request, user, settings, db=db, agent_role="kol_review", symbol=sym)

    t0 = time.perf_counter()
    lock_key = rt.resolve_sf_lock_key(cache_key)
    acquired = rt.acquire_single_flight(lock_key, ttl_seconds=30.0)
    engine_mode = "公开社区直采"
    model_used = ""
    try:
        if not acquired:
            payload = get_stock_kol_reviews(db, sym, settings=settings)
            payload["cache_hit"] = True
            payload["quota_consumed"] = False
            return payload

        dossier = get_stock_intel_dossier(db, sym, user_id=user.user_id)
        tech_ctx = _build_stock_grounding_context(db, sym)
        stock_name = str(dossier.get("name") or sym.split(".")[0])
        td_iso = (_latest_db_trade_date(db, settings) or datetime.now(CN_TZ).date().isoformat())[:10]

        posts = fetch_public_stock_posts(sym, stock_name, limit_per_source=6)
        ingest_stats = ingest_kol_posts(
            db,
            posts,
            default_symbol=sym,
            default_stock_name=stock_name,
            trade_date_iso=td_iso,
        )

        real_today = count_real_reviews_for_date(db, sym, td_iso)
        if real_today == 0 and ingest_stats.get("saved_reviews", 0) == 0:
            personas = _load_school_personas()
            ai_views, engine_mode, model_used = await _try_llm_ai_school_views(
                sym, stock_name, dossier, personas, settings, db=db, tech_ctx=tech_ctx
            )
            if not ai_views:
                ai_views = _synthesize_ai_school_offline(sym, stock_name, dossier, personas)
                engine_mode = "内置规则流派推演"
                model_used = ""

            price = safe_float(dossier.get("price"), 0.0)
            pct = safe_float(dossier.get("pct_chg"), 0.0)
            boards = int(dossier.get("boards") or 0)
            real_vm = safe_float(tech_ctx.get("volMult"), 1.0)
            lhb_profile = str(((dossier.get("lhb") or {}).get("latest") or {}).get("seat_profile") or "")
            anom_risk = str((dossier.get("anomaly") or {}).get("risk_level") or "SAFE")
            c_obj = _build_crowding_obj(dossier)

            for view in ai_views:
                cross_grade, cross_note = evaluate_clip_mention(
                    stance="WATCH" if view["stance"] == "DIVERGE" else view["stance"],
                    pct_chg=pct,
                    boards=boards,
                    vol_mult=real_vm,
                    crowding=c_obj,
                    lhb_profile=lhb_profile,
                    anomaly_risk=anom_risk,
                    meta_pct=0,
                )
                c_hash = compute_review_content_hash(
                    source_platform="AI流派推演",
                    author_name=view["author_name"],
                    symbol=sym,
                    title_and_excerpt=view["summary_text"],
                    trade_date=td_iso,
                )
                insert_review_if_new(
                    db,
                    {
                        "trade_date": td_iso,
                        "symbol": sym,
                        "stock_name": stock_name,
                        "author_id": None,
                        "author_name": view["author_name"],
                        "author_tier": "AI",
                        "source_platform": "AI流派推演",
                        "source_url": "",
                        "content_hash": c_hash,
                        "published_at": datetime.now(CN_TZ).strftime("%Y-%m-%d %H:%M:%S"),
                        "stance": view["stance"],
                        "summary_text": view["summary_text"],
                        "key_levels_text": view["key_levels_text"],
                        "raw_excerpt": view["summary_text"],
                        "is_ai_simulated": True,
                        "crosscheck_grade": cross_grade,
                        "crosscheck_note": cross_note,
                        "entry_close": price if price > 0 else None,
                        "outcome_status": "NA",
                    },
                )

        rt.set_json(
            cache_key,
            {"symbol": sym, "trade_date": td_iso, "cached_at": datetime.now(CN_TZ).isoformat()},
            ttl_seconds=ONDEMAND_CACHE_TTL_SEC,
        )
        record_ai_usage_event(
            db,
            user_id=user.user_id,
            agent_role="kol_review",
            symbol=sym,
            engine_mode=engine_mode,
            model_name=model_used,
            status="OK",
            latency_ms=int((time.perf_counter() - t0) * 1000),
        )
    finally:
        if acquired:
            rt.release_single_flight(lock_key)

    payload = get_stock_kol_reviews(db, sym, settings=settings)
    payload["cache_hit"] = False
    payload["quota_consumed"] = True
    return payload
