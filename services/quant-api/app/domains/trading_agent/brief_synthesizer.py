"""Slot-specific observations and the persisted markdown share one structured source."""

from __future__ import annotations

from typing import Any

from duckdb import CatalogException

from app.domains.cross_market.clocks import cn_time
from app.domains.cross_market.service import brief_context
from app.domains.cross_market.subtheme_catalog import display_text
from app.domains.market.pulse_fields import observed
from app.domains.review.panoramic.briefing import capital_lines, compact_camps
from app.domains.sector.radar_service import get_dual_engine_sector_board
from app.domains.trading_agent.collector_service import slot_cutoff_cn
from app.engines.call_auction.tail_guard import TAIL_PATTERN_LABELS
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float

from .tool_readers_structure import stock_structure

SLOTS = {
    "PREMARKET_0845": ("盘前前瞻", "隔夜催化与上个交易日五大阵营及结构共振，注明仓位纪律"),
    "AUCTION_0926": ("竞价核验", "核对冻结矩阵和竞价尾段抢筹或砸盘，给出开盘承接条件"),
    "INTRADAY_ALERT": ("盘中异动", "仅分析通过实质门槛的事件，用可核对的分时量价验证承接"),
    "POSTMARKET_1730": ("盘后复盘", "结合五大阵营、连续净买、共振与排雷、缠论及平台、股性和五条共振主线"),
}


def _build_dual_engine_sector_spotlight(db: DuckDBClient, td_iso: str) -> dict[str, Any]:
    """Compute Top 3~5 dual-engine resonance sectors & crowded warnings for morning/evening briefs."""
    try:
        super_board = get_dual_engine_sector_board(db, level="SUPER", trade_date=td_iso, limit=12)
        ind_board = get_dual_engine_sector_board(db, level="INDUSTRY", trade_date=td_iso, limit=8)
        focus_top5 = [
            {
                "sector_code": s.get("sector_code", ""),
                "sector_name": s.get("sector_name", ""),
                "lifecycle_stage": s.get("lifecycle_stage", "NEUTRAL"),
                "lifecycle_label": s.get("lifecycle_label", "轮动观察"),
                "resonance_score": s.get("resonance_score", 0.0),
                "red_ratio_pct": s.get("red_ratio_pct", 0.0),
                "rs_5d_pct": s.get("rs_5d_pct", 0.0),
                "vol_ratio_5d": s.get("vol_ratio_5d", 1.0),
                "zt_cnt": s.get("zt_cnt", 0),
                "core_leaders": [c.get("name") for c in (s.get("core_leaders") or [])[:3]],
            }
            for s in (super_board.get("focus_top5") or [])[:5]
        ]
        crowded = [
            str(s.get("sector_name") or "")
            for s in (super_board.get("sectors") or [])
            if str(s.get("lifecycle_stage") or "").upper() == "CROWDED"
        ][:3]
        top_industries = [
            f"{s.get('sector_name')}({s.get('lifecycle_label')}·{safe_float(s.get('resonance_score')):.0f}分)"
            for s in (ind_board.get("focus_top5") or [])[:4]
        ]
        return {"focus_top5": focus_top5, "crowded": crowded, "top_industries": top_industries}
    except Exception:
        return {"focus_top5": [], "crowded": [], "top_industries": []}


def market_signals(db, day, *, auction=False):
    try:
        rows = db.fetchall_dicts(
            """SELECT tail_pattern,COUNT(*) AS n FROM daily_auction_tick_features
            WHERE trade_date=? AND tick_count>0 GROUP BY tail_pattern""",
            [day],
        )
    except CatalogException:
        rows = []
    counts = {
        TAIL_PATTERN_LABELS[r["tail_pattern"]]: r["n"]
        for r in rows
        if r["tail_pattern"] in TAIL_PATTERN_LABELS
    }
    structures = []
    if not auction:
        leaders = db.fetchall_dicts(
            """SELECT symbol,name FROM screener_daily_snapshot WHERE trade_date=?
                                  AND amount_yi>0 ORDER BY amount_yi DESC,symbol LIMIT 5""",
            [day],
        )
        for row in leaders:
            shape = stock_structure(db, row["symbol"], day)
            if shape:
                structures.append(
                    {
                        **row,
                        "chan": shape["chan"]["summary"],
                        "platform": shape["breakout_pullback"],
                        "dna": shape["stock_dna"]["dna_tag"],
                    }
                )
    return dict(signal_day=day, auction_tail=counts, structure_signals=structures)


def slot_context(db, day, slot, gate, spotlight, camps, offline, auction=None, *, live_only=False, cutoff_cn=None):
    deadline = slot_cutoff_cn(day, slot)
    cutoff_cn = min(deadline, cn_time(cutoff_cn)) if cutoff_cn else deadline
    observation = gate.get("trade_date") if slot == "PREMARKET_0845" else day
    data = dict(
        slot_kind=slot,
        instruction=SLOTS[slot][1],
        trade_date=day,
        **brief_context(db, day, observation, cutoff_cn, live_only=live_only),
        dual_engine_sectors=spotlight,
        offline_only=offline,
        gate=gate,
    )
    if observation:
        data.update(market_signals(db, observation, auction=slot == "AUCTION_0926"))
    if auction is not None:
        data["auction"] = auction
    summary = compact_camps(camps)
    if summary.get("has_lhb_data") and summary.get("camps"):
        data["capital_camps_summary"] = summary
    return data


def title_for(day, gate, context, picks, catalysts):
    slot = (context or {}).get("slot_kind", "")
    label = SLOTS.get(slot, ("主线研判", ""))[0]
    focus = ((context or {}).get("dual_engine_sectors") or {}).get("focus_top5") or []
    themes = [r.get("sector_name") for r in focus] + [p.get("industry") for p in picks]
    themes.extend(t for c in catalysts for t in c.get("themes") or [] if isinstance(t, str))
    theme = next((t for t in themes if t), "主线待核")
    return f"{day} {label} · {gate['emotion_stage']} · {theme}"


def _market_sections(data):
    us = data.get("cross_market_us") or {}
    overseas = []
    for key, label in (("strong", "领涨"), ("weak", "领跌")):
        for row in us.get(key) or []:
            name, day = row.get("subtheme_name"), row.get("us_trade_date")
            changes = [
                f"{period}{value:+.2f}%"
                for field, period in (("ret_1d", "单日"), ("ret_5d", "近五日"))
                if (value := observed(row.get(field))) is not None
            ]
            if name and day and changes:
                overseas.append(f"- {day} {label} · {display_text(name)}，" + "，".join(changes))
    if overseas:
        yield "### 【隔夜美股板块风向】"
        yield "\n".join(overseas)

    early = data.get("early_ignition") or {}
    domestic = []
    for row in early.get("latent_directions") or []:
        names = "、".join(display_text(p["name"]) for p in row["picks"])
        domestic.append(f"- {row['wave_label']} · {display_text(row['name'])}" + (f"，关注{names}" if names else ""))
    for row in early.get("subthemes") or []:
        if not row.get("subtheme_name") or not row.get("stage_label"):
            continue
        count = observed(row.get("strategy_cluster_cnt"), positive=True)
        hits = f"，策略选出 {int(count)} 只" if count else ""
        domestic.append(f"- {row['stage_label']} · {display_text(row['subtheme_name'])}{hits}")
    for row in early.get("strategy_clusters") or []:
        count = observed(row.get("stock_count"), positive=True)
        strategies = observed(row.get("strategy_count"), positive=True)
        if row.get("cluster_name") and count:
            origin = f"{int(strategies)} 个策略" if strategies else "策略"
            domestic.append(
                f"- 策略集群 · {display_text(row['cluster_name'])}，{origin}集中选出 {int(count)} 只"
            )
    if domestic and early.get("trade_date"):
        yield "### 【细分初动与策略集群】"
        yield f"交易日 {early['trade_date']}\n\n" + "\n".join(domestic)


def render_brief(context, funnel):
    report = funnel.get("report") or {}
    picks = funnel["picks"]
    gate = funnel["market_gate"]
    title = funnel["brief_title"]
    summary = funnel["brief_summary"]
    data = {
        **context,
        **report,
        "brief_title": title,
        "brief_summary": summary,
        "degraded": not report.get("market_thesis"),
        "gate": gate,
        "picks_count": len(picks),
        "catalysts_count": len(funnel["catalysts"]),
        "s_count": sum(p["grade"] == "S" for p in picks),
        "avoid_count": sum(p["grade"] == "AVOID" for p in picks),
    }
    lines = [
        "### " + title,
        summary,
        f"仓位上限 {gate.get('position_cap_pct', 0)}% · {gate.get('arbitration_decision', '')}",
    ]
    if data["degraded"]:
        lines.insert(1, "未取得完整战报，以下为数据核验。")
    lines.extend(_market_sections(data))
    if data.get("auction_tail"):
        lines.append("竞价尾段 · " + "，".join(f"{k} {n} 只" for k, n in data["auction_tail"].items()))
    if data.get("capital_camps_summary"):
        lines.extend(["### 【五大资金阵营与机构游资动向】", *capital_lines(data["capital_camps_summary"])])
    for r in data.get("structure_signals") or []:
        lines.append(
            " · ".join([r["name"], r["chan"], r["dna"]] + (["紧致平台回踩确认"] if r["platform"] else []))
        )
    for s in (data.get("dual_engine_sectors") or {}).get("focus_top5", [])[:5]:
        lines.append(
            f"- {s['sector_name']} · {s.get('lifecycle_label', '')} · "
            + "、".join(filter(None, s.get("core_leaders") or []))
        )
    if data["degraded"]:
        pick_cat_ids = {
            p.get("catalyst_id")
            for p in picks
            if (p.get("quant_facts") or {}).get("has_catalyst_resonance") and p.get("catalyst_id")
        }
        market_cats = [
            c for c in funnel["catalysts"]
            if c.get("event_type") != "盘面主线驱动"
            and c.get("catalyst_id") not in pick_cat_ids
            and not c.get("candidate_symbols")
        ]
        stock_cats = [
            c for c in funnel["catalysts"]
            if c.get("event_type") != "盘面主线驱动"
            and (c.get("catalyst_id") in pick_cat_ids or c.get("candidate_symbols"))
        ]
        if market_cats:
            lines.append("### 【市场与行业背景快讯】")
            lines.extend("- " + c["title"] for c in market_cats[:4])
        if stock_cats:
            lines.append("### 【个股直接催化】")
            lines.extend("- " + c["title"] for c in stock_cats[:4])
        elif not market_cats:
            lines.extend("- " + c["title"] for c in funnel["catalysts"][:4])
    return "\n\n".join(lines), data
