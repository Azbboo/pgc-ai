from typing import Any

from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float

from .custom_tracks_store import make_custom_track_key, sanitize_track_dict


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
                    [
                        str(x["symbol"]),
                        f"{x.get('industry') or short_nm} · 成交{safe_float(x.get('amount_yi')):0.1f}亿",
                    ]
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
        "subtitle": catalyst_note.strip()[:90]
        or f"围绕「{concept_name.strip()}」实盘标的自动分层的轮动与低位埋伏图谱",
        "unit_cost_ref": "本地实盘概念聚合 · 支持手动微调标的",
        "causal_root": f"{concept_name.strip()[:18]}异动催化",
        "causal_root_sub": catalyst_note.strip()[:56] or "按实盘强弱与成交容量自动分层",
        "parts": parts,
    }
    cleaned, _ = sanitize_track_dict(db, raw_draft, quote_td=quote_td)
    return cleaned
