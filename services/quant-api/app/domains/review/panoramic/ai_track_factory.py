"""Unmapped Emerging Theme Radar & Anti-Hallucination AI Concept Track Factory.

1. `discover_emerging_unmapped_themes`: Scans live hot concepts (`theme_rotation_daily` + `screener_daily_snapshot`)
   and surfaces surging themes NOT yet covered by built-in/public/user panoramic tracks.
2. `generate_dynamic_track_draft`:
   - Injects real A-share concept constituents & today's limit-ups into the LLM prompt.
   - Verifies EVERY generated stock against live DuckDB master (name-first lookup eliminates LLM code typos).
   - Automatically falls back to deterministic local quantitative clustering when no LLM key is configured.
"""

from __future__ import annotations

import json
import re
import time
from typing import Any

from app.config import Settings, get_settings
from app.domains.copilot.llm_gateway import pop_last_llm_usage, reset_last_llm_usage
from app.domains.review.panoramic.anatomy_specs import AnatomyTrackSpec
from app.domains.review.panoramic.custom_tracks_store import (
    build_a_share_lookup,
    make_custom_track_key,
    resolve_verified_symbol,
    sanitize_track_dict,
)
from app.domains.review.panoramic.diffusion_taxonomy import is_noise_sub_theme
from app.domains.review.panoramic.evidence import count, metric
from app.domains.review.panoramic.helpers import _panoramic_cache, _panoramic_cache_lock
from app.infra.redis_client import get_redis_runtime
from app.services.agent_service import (
    _call_openai_compat_llm,
    _record_agent_usage,
    _resolve_llm_effective,
)
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float

_BROAD_INDUSTRY_SKIP = {
    "软件服务",
    "元器件",
    "电气设备",
    "专用机械",
    "机械基件",
    "汽车配件",
    "通信设备",
    "互联网",
    "化工原料",
    "小金属",
    "综合类",
}

_FACTORY_SYSTEM_PROMPT = """你是资深 A 股游资题材与产业链拆解专家。请把用户给出的新兴概念或突发催化拆解为 4~5 条清晰的 A 股传导细分分支，并严格只返回纯 JSON 对象（不要输出任何 Markdown 围栏或多余说明文字）。

JSON 格式要求：
{
  "name": "题材全称（6~14字，纯中文交易术语）",
  "short_name": "简短菜单名（4~6字）",
  "kind": "macro_flow 或 geo_map（涉及全球产区/海峡/关税地缘选 geo_map，其余选 macro_flow）",
  "subtitle": "一句话催化与逻辑概括（25~45字）",
  "unit_cost_ref": "一句话定性标签（如：政策突发催化 · 高弹性新主线）",
  "causal_root": "左侧核心驱动源标题（10~20字）",
  "causal_root_sub": "驱动源副说明（15~32字）",
  "geo_origin": {"lon": 104.0, "lat": 35.0, "label": "仅 geo_map 需要，事件策源地"},
  "match_keywords": ["主关键词", "别名1", "别名2"],
  "parts": [
    {
      "name": "细分环节名（5~10字）",
      "tier_label": "2~5字层级标签（如 核心先手 / 硬件底座 / 低位补涨）",
      "cost_share_pct": 28,
      "barrier_tag": "6~12字核心看点",
      "description": "30~55字交易视角解释",
      "causal_bridge": "10~18字传导路径",
      "causal_effect": "10~18字受益结果",
      "geo_lon": 116.4,
      "geo_lat": 39.9,
      "geo_region": "仅 geo_map 需要，区域名称",
      "stocks": [
        {"name": "真实A股简称", "symbol": "6位代码.SH或.SZ", "role": "8~14字该股在此环节的精准角色"}
      ]
    }
  ]
}

铁律：
1. 只能挑选真实存在的 A 股上市股票（严禁港股/美股/未上市公司/ST股），每分支 4~6 只，优先参考下方提供的实盘候选股；
2. 严禁出现任何研发技术词（如 API/JSON/DuckDB/Redis/VWAP/SOP/工程）。"""


def _is_theme_covered(theme_name: str, all_specs: list[AnatomyTrackSpec]) -> bool:
    clean = theme_name.strip()
    if not clean:
        return True
    for sp in all_specs:
        if clean in sp.name or sp.short_name in clean or clean in sp.short_name:
            return True
        if any(kw and (kw in clean or clean in kw) for kw in sp.match_keywords):
            return True
    return False


def discover_emerging_unmapped_themes(
    db: DuckDBClient,
    quote_td: str,
    all_specs: list[AnatomyTrackSpec],
    *,
    limit: int = 5,
) -> list[dict[str, Any]]:
    """Surface today's hot concepts/industries that are NOT yet covered by any existing panoramic track."""
    candidates: list[dict[str, Any]] = []
    seen_names: set[str] = set()

    # Source 0: Live hot-money panoramic cache (Redis first, in-memory fallback)
    cached_payload = get_redis_runtime().get_json(f"pgc:review:panoramic:{quote_td}") if quote_td else None
    if not isinstance(cached_payload, dict):
        with _panoramic_cache_lock:
            cached_entry = _panoramic_cache.get(quote_td) if quote_td else None
            cached_payload = cached_entry[1] if cached_entry else None
    if isinstance(cached_payload, dict):
        for ml in (cached_payload.get("mainline_and_height") or {}).get("mainlines") or []:
            tname = str(ml.get("theme_name") or "").strip()
            if not tname or tname in seen_names or is_noise_sub_theme(tname) or _is_theme_covered(tname, all_specs):
                continue
            seen_names.add(tname)
            roles = ml.get("roles") or []
            candidates.append(
                {
                    "theme_name": tname,
                    "pct_chg": metric(ml.get("pct_chg"),digits=2),
                    "zt_count": count(ml.get("zt_count")),
                    "net_inflow_yi": metric(ml.get("main_net_yi")),
                    "catalyst_note": str(ml.get("catalyst_reason") or "").strip()[:80],
                    "sample_stocks": [str(r.get("name")) for r in roles[:4] if r.get("name")],
                }
            )
        for br in (cached_payload.get("diffusion_map") or {}).get("branch_nodes") or []:
            tname = str(br.get("label") or "").strip()
            if not tname or tname in seen_names or is_noise_sub_theme(tname) or _is_theme_covered(tname, all_specs):
                continue
            if safe_float(br.get("pct_chg"), 0.0) < 1.5 and (count(br.get("zt_count")) or 0) < 1:
                continue
            seen_names.add(tname)
            candidates.append(
                {
                    "theme_name": tname,
                    "pct_chg": metric(br.get("pct_chg"),digits=2),
                    "zt_count": count(br.get("zt_count")),
                    "net_inflow_yi": metric(br.get("main_net_yi")),
                    "catalyst_note": f"由「{br.get('parent_name') or '主线'}」外溢扩散，当日 {safe_float(br.get('pct_chg'), 0.0):+.2f}%",
                    "sample_stocks": [],
                }
            )

    # Source 1: `theme_rotation_daily` (curated hot themes for latest trading day)
    tr_td=quote_td
    if tr_td:
        rows = db.fetchall_dicts(
            """
            SELECT theme_name, sector_gain_pct, net_inflow_yi, catalyst_note, heat_score
            FROM theme_rotation_daily
            WHERE trade_date = ?
            ORDER BY heat_score DESC, sector_gain_pct DESC
            LIMIT 24
            """,
            [str(tr_td)[:10]],
        )
        for r in rows:
            tname = str(r.get("theme_name") or "").strip()
            if not tname or tname in seen_names or is_noise_sub_theme(tname):
                continue
            if _is_theme_covered(tname, all_specs):
                continue
            pct = metric(r.get("sector_gain_pct"),digits=2)
            net_yi = metric(r.get("net_inflow_yi"))
            seen_names.add(tname)
            candidates.append(
                {
                    "theme_name": tname,
                    "pct_chg": pct,
                    "zt_count": None,
                    "net_inflow_yi": net_yi,
                    "catalyst_note": str(r.get("catalyst_note") or "").strip()[:80],
                    "sample_stocks": [],
                }
            )

    # Source 2: Live `screener_daily_snapshot` + `stock_directory` surging industries with limit-ups
    if quote_td and len(candidates) < limit:
        ind_rows = db.fetchall_dicts(
            """
            SELECT COALESCE(d.industry, '') AS ind,
                   AVG(s.pct_chg) AS avg_pct,
                   COUNT(lp.symbol) AS zt_cnt,
                   COUNT(*) AS cnt,
                   STRING_AGG(s.name, ',') FILTER (WHERE s.pct_chg >= 4.0) AS leaders
            FROM screener_daily_snapshot s
            JOIN stock_directory d ON UPPER(d.symbol) = UPPER(s.symbol)
            LEFT JOIN (SELECT DISTINCT trade_date,UPPER(symbol) symbol FROM limit_pool_history
                       WHERE limit_type='u' AND is_break=FALSE) lp
              ON lp.symbol=UPPER(s.symbol) AND lp.trade_date=s.trade_date
            WHERE s.trade_date = ? AND isfinite(s.pct_chg) AND s.close>0
              AND COALESCE(d.industry, '') != ''
              AND UPPER(s.name) NOT LIKE '%ST%'
              AND s.name NOT LIKE '%退%'
            GROUP BY d.industry
            HAVING COUNT(*) >= 8 AND (AVG(s.pct_chg) >= 1.2 OR COUNT(lp.symbol) >= 2)
            ORDER BY zt_cnt DESC, avg_pct DESC
            LIMIT 25
            """,
            [quote_td],
        )
        for r in ind_rows:
            ind = str(r.get("ind") or "").strip()
            if not ind or ind in seen_names or ind in _BROAD_INDUSTRY_SKIP or is_noise_sub_theme(ind):
                continue
            if _is_theme_covered(ind, all_specs):
                continue
            seen_names.add(ind)
            leaders = [x.strip() for x in str(r.get("leaders") or "").split(",") if x.strip()][:4]
            candidates.append(
                {
                    "theme_name": ind,
                    "pct_chg": round(safe_float(r.get("avg_pct"), 0.0), 2),
                    "zt_count": int(safe_float(r.get("zt_cnt"), 0)),
                    "net_inflow_yi": None,
                    "catalyst_note": f"当日行业均涨 {safe_float(r.get('avg_pct'), 0.0):+.2f}% · 领涨：{'/'.join(leaders[:3])}"
                    if leaders
                    else "",
                    "sample_stocks": leaders,
                }
            )

    candidates.sort(key=lambda x: ((x["zt_count"] or 0) * 1.6 + (x["pct_chg"] or 0)), reverse=True)
    return candidates[:limit]


def _collect_ground_truth_stocks(
    db: DuckDBClient,
    concept_name: str,
    catalyst_note: str,
    quote_td: str,
) -> list[dict[str, Any]]:
    """Gather real live A-share stocks matching concept name, industry, or catalyst keywords."""
    tokens = [
        tok
        for tok in re.split(r"[\s,，、；;·/|+]+", f"{concept_name} {catalyst_note}")
        if len(tok.strip()) >= 2
    ]
    base_kw = concept_name.strip()
    if base_kw and base_kw not in tokens:
        tokens.insert(0, base_kw)

    matched_syms: list[str] = []
    seen: set[str] = set()

    # 1. Check `theme_rotation_daily` + `theme_members_cache` if concept matches an indexed theme
    if base_kw:
        tm_rows = db.fetchall_dicts(
            """
            SELECT theme_id, theme_name
            FROM theme_rotation_daily
            WHERE theme_name LIKE ?
            ORDER BY trade_date DESC
            LIMIT 3
            """,
            [f"%{base_kw[:6]}%"],
        )
        for tr in tm_rows:
            tid = str(tr.get("theme_id") or "")
            if not tid:
                continue
            mem = db.fetchone_dict(
                """
                SELECT symbols_json
                FROM theme_members_cache
                WHERE theme_symbol = ?
                ORDER BY trade_date DESC
                LIMIT 1
                """,
                [tid],
            )
            if mem and mem.get("symbols_json"):
                try:
                    syms = json.loads(str(mem["symbols_json"]))
                    for s in syms:
                        su = str(s).strip().upper()
                        if su and su not in seen:
                            seen.add(su)
                            matched_syms.append(su)
                except Exception:
                    pass

    # 2. Match `stock_directory` industry / name against tokens
    for tok in tokens[:4]:
        like = f"%{tok[:8]}%"
        rows = db.fetchall_dicts(
            """
            SELECT UPPER(symbol) AS symbol
            FROM stock_directory
            WHERE (industry LIKE ? OR name LIKE ?)
              AND UPPER(name) NOT LIKE '%ST%'
              AND name NOT LIKE '%退%'
            LIMIT 40
            """,
            [like, like],
        )
        for r in rows:
            su = str(r.get("symbol") or "").strip().upper()
            if su and su not in seen:
                seen.add(su)
                matched_syms.append(su)
        if len(matched_syms) >= 50:
            break

    if not matched_syms:
        return []

    placeholders = ",".join("?" for _ in matched_syms[:60])
    if quote_td:
        q_rows = db.fetchall_dicts(
            f"""
            SELECT UPPER(s.symbol) AS symbol, s.name, s.pct_chg, s.amount_yi,
                   COALESCE(d.industry, '') AS industry
            FROM screener_daily_snapshot s
            LEFT JOIN stock_directory d ON UPPER(d.symbol) = UPPER(s.symbol)
            WHERE s.trade_date = ? AND UPPER(s.symbol) IN ({placeholders})
              AND s.close > 0
            ORDER BY s.pct_chg DESC, s.amount_yi DESC
            LIMIT 36
            """,
            [quote_td, *matched_syms[:60]],
        )
        if q_rows:
            return q_rows

    return db.fetchall_dicts(
        f"""
        SELECT UPPER(symbol) AS symbol, name, 0.0 AS pct_chg, 0.0 AS amount_yi, COALESCE(industry, '') AS industry
        FROM stock_directory
        WHERE UPPER(symbol) IN ({placeholders})
        LIMIT 30
        """,
        matched_syms[:60],
    )


def _extract_json_object(raw_text: str) -> dict[str, Any] | None:
    text = raw_text.strip()
    if "```" in text:
        m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.DOTALL)
        if m:
            text = m.group(1)
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        parsed = json.loads(text[start : end + 1])
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


def _build_quant_fallback_draft(
    db: DuckDBClient,
    *,
    concept_name: str,
    catalyst_note: str,
    preferred_kind: str,
    quote_td: str,
    ground_truth: list[dict[str, Any]],
) -> dict[str, Any]:
    """Deterministic zero-LLM fallback grouping live matched stocks into 4 actionable trader tiers."""
    pool = list(ground_truth)
    if len(pool) < 4 and quote_td:
        # Broaden fallback to top active non-ST market stocks matching any 2-char slice or top gainers
        extra = db.fetchall_dicts(
            """
            SELECT UPPER(s.symbol) AS symbol, s.name, s.pct_chg, s.amount_yi,
                   COALESCE(d.industry, 'A股') AS industry
            FROM screener_daily_snapshot s
            LEFT JOIN stock_directory d ON UPPER(d.symbol) = UPPER(s.symbol)
            WHERE s.trade_date = ? AND s.close > 0
              AND UPPER(s.name) NOT LIKE '%ST%' AND s.name NOT LIKE '%退%'
            ORDER BY s.pct_chg DESC, s.amount_yi DESC
            LIMIT 16
            """,
            [quote_td],
        )
        seen = {str(x["symbol"]) for x in pool}
        for row in extra:
            if str(row["symbol"]) not in seen:
                pool.append(row)
                seen.add(str(row["symbol"]))

    by_pct = sorted(pool, key=lambda x: safe_float(x.get("pct_chg"), 0.0), reverse=True)
    by_amt = sorted(pool, key=lambda x: safe_float(x.get("amount_yi"), 0.0), reverse=True)

    p1 = by_pct[:5]
    used = {str(x["symbol"]) for x in p1}
    p2 = [x for x in by_amt if str(x["symbol"]) not in used][:5]
    used.update(str(x["symbol"]) for x in p2)
    rem = [x for x in by_pct if str(x["symbol"]) not in used]
    mid = max(1, len(rem) // 2)
    p3 = rem[: min(5, mid)]
    p4 = rem[min(5, mid) : min(10, mid + 5)]

    short_nm = concept_name.strip()[:6]
    kind = "geo_map" if preferred_kind == "geo_map" else "macro_flow"
    tiers = [
        ("前排领涨先锋", "情绪龙头", 32, "up", "率先放量涨停或领涨，锚定题材高度", p1),
        ("容量核心中军", "趋势承接", 28, "gold", "大资金主战场，承接板块中军流动性", p2),
        ("低位启动补涨", "一阶扩散", 22, "optic", "位置偏低开始放量，承接前排外溢", p3),
        ("滞涨潜伏观察", "高赔率埋伏", 18, "emerald", "尚未充分定价，适合分歧日逢低观察", p4),
    ]

    parts: list[dict[str, Any]] = []
    for idx, (t_nm, t_lbl, wt, acc, desc, grp) in enumerate(tiers):
        if not grp:
            continue
        parts.append(
            {
                "part_id": f"fb_p{idx + 1}",
                "code": f"{idx + 1:02d}",
                "name": f"{short_nm}·{t_nm}",
                "tier_label": t_lbl,
                "cost_share_pct": wt,
                "barrier_tag": t_lbl,
                "description": desc,
                "causal_bridge": f"{short_nm}资金强弱分层",
                "causal_effect": desc[:18],
                "core_stocks": [
                    [str(x["symbol"]), f"{x.get('industry') or short_nm} · 成交{safe_float(x.get('amount_yi')):0.1f}亿"]
                    for x in grp
                ],
                "accent": acc,
            }
        )

    raw_draft = {
        "track_key": make_custom_track_key(concept_name),
        "name": concept_name.strip()[:24],
        "short_name": short_nm,
        "kind": kind,
        "subtitle": catalyst_note.strip()[:90] or f"围绕「{concept_name.strip()}」实盘标的自动分层的轮动与低位埋伏图谱",
        "unit_cost_ref": "本地实盘概念聚合 · 支持手动微调标的",
        "causal_root": f"{concept_name.strip()[:18]}异动催化",
        "causal_root_sub": catalyst_note.strip()[:56] or "按实盘强弱与成交容量自动分层",
        "parts": parts,
    }
    cleaned, _ = sanitize_track_dict(db, raw_draft, quote_td=quote_td)
    return cleaned


async def generate_dynamic_track_draft(
    db: DuckDBClient,
    user_id: str,
    *,
    concept_name: str,
    catalyst_note: str = "",
    preferred_kind: str = "auto",
    trade_date: str | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Generate a live-verified panoramic track draft via LLM (with strict ticker validation & quant fallback)."""
    t0 = time.perf_counter()
    cfg = settings or get_settings()
    quote_td = str(
        trade_date
        or db.fetch_scalar("SELECT CAST(MAX(trade_date) AS VARCHAR) FROM screener_daily_snapshot")
        or ""
    )[:10]

    clean_concept = concept_name.strip()[:36]
    clean_catalyst = catalyst_note.strip()[:300]
    ground_truth = _collect_ground_truth_stocks(db, clean_concept, clean_catalyst, quote_td)
    name_to_sym, sym_to_name, code6_to_sym = build_a_share_lookup(db, quote_td=quote_td)

    engine = "本地量化引擎"
    discarded_names: list[str] = []
    draft: dict[str, Any] | None = None
    _base_url, resolved_model, resolved_key = _resolve_llm_effective(cfg, db=db)

    if resolved_key:
        gt_lines = [
            f"- {r['name']}({r['symbol']}) 行业:{r.get('industry') or 'A股'} 今日:{safe_float(r.get('pct_chg')):+.2f}% 成交:{safe_float(r.get('amount_yi')):.1f}亿"
            for r in ground_truth[:28]
        ]
        kind_hint = (
            "强制使用 geo_map（请填精准经纬度 geo_origin 与每分支 geo_lon/geo_lat）"
            if preferred_kind == "geo_map"
            else "优先使用 macro_flow"
            if preferred_kind == "macro_flow"
            else "自动判断：若涉及全球产区/海峡/多国关税则选 geo_map，否则选 macro_flow"
        )
        user_prompt = (
            f"请拆解 A 股新题材/概念：【{clean_concept}】\n"
            f"催化与背景说明：{clean_catalyst or '请结合近期 A 股真实产业与题材炒作逻辑拆解'}\n"
            f"图谱模式要求：{kind_hint}\n"
            + (
                "当前实盘行情库中匹配到的真实候选参考股（可优先选用并补充你确信的真实 A 股核心股）：\n"
                + "\n".join(gt_lines)
                if gt_lines
                else "请挑选你高度确信的真实 A 股上市标的（准确填写简称与代码），系统将逐只向实盘标的库反查验真。"
            )
        )
        reset_last_llm_usage()
        raw_reply = await _call_openai_compat_llm(_FACTORY_SYSTEM_PROMPT, user_prompt, cfg, db=db)
        if raw_reply:
            p_tok, c_tok = pop_last_llm_usage(
                prompt_chars=len(_FACTORY_SYSTEM_PROMPT) + len(user_prompt),
                completion_chars=len(raw_reply),
            )
            parsed = _extract_json_object(raw_reply)
            if parsed and isinstance(parsed.get("parts"), list) and parsed["parts"]:
                if preferred_kind in ("macro_flow", "geo_map"):
                    parsed["kind"] = preferred_kind
                cleaned, disc = sanitize_track_dict(
                    db,
                    parsed,
                    force_key=make_custom_track_key(clean_concept),
                    quote_td=quote_td,
                )
                total_verified = sum(len(p["core_stocks"]) for p in cleaned["parts"])
                if total_verified >= 3:
                    draft = cleaned
                    discarded_names = disc
                    engine = f"大模型 ({resolved_model})"
                    _record_agent_usage(
                        db, user_id, "atlas_factory", clean_concept, "大模型", "OK", t0, cfg,
                        prompt_tokens=p_tok, completion_tokens=c_tok,
                    )

    if draft is None:
        _record_agent_usage(db, user_id, "atlas_factory", clean_concept, "量化规则视图", "OK", t0, cfg)
        draft = _build_quant_fallback_draft(
            db,
            concept_name=clean_concept,
            catalyst_note=clean_catalyst,
            preferred_kind=preferred_kind,
            quote_td=quote_td,
            ground_truth=ground_truth,
        )

    # Enrich each verified stock entry with its exact live name for UI preview/editing
    verified_total = 0
    for part in draft["parts"]:
        enriched_stocks = []
        for sym, note in part["core_stocks"]:
            hit = resolve_verified_symbol(sym, "", name_to_sym, sym_to_name, code6_to_sym)
            v_sym, v_nm = hit if hit else (sym, sym)
            enriched_stocks.append({"symbol": v_sym, "name": v_nm, "part_note": note})
            verified_total += 1
        part["stocks"] = enriched_stocks

    return {
        "draft": draft,
        "verification": {
            "engine": engine,
            "verified_stock_count": verified_total,
            "discarded_count": len(discarded_names),
            "discarded_names": discarded_names[:8],
            "ground_truth_hits": len(ground_truth),
            "trade_date": quote_td,
        },
    }
