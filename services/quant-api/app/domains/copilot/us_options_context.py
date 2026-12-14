"""US Options Grounding Context Builder for AI Copilot (Spot, IVR, 3 Expirations, GEX, Flow)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from app.config import Settings, get_settings
from app.connectors.us_market.massive_reference import fetch_us_news
from app.connectors.us_market.us_events_calendar import fetch_us_earnings_calendar
from app.domains.market.pulse_fields import observed
from app.domains.us_options.flow_evidence import instant
from app.domains.us_options.flow_service import list_us_flow
from app.domains.us_options.market_service import (
    get_us_expirations,
    get_us_gex_structure,
    get_us_quote_and_bars,
    validate_pool_symbol,
)
from app.infra.redis_client import RedisRuntime, get_redis_runtime
from app.storage.duckdb_client import DuckDBClient, get_db
from app.storage.us_duckdb_client import UsDuckDBClient, get_us_duckdb
from app.utils.math_safe import safe_float


def _compute_252d_ivr(us_db: UsDuckDBClient | None, underlying: str) -> tuple[float | None, int, str | None]:
    if us_db is None:
        return None, 0, None
    try:
        stats = us_db.fetchone_dict(
            """
            SELECT COUNT(*) AS sample_days,MAX(trade_date) AS latest_day,
                   MIN(atm_iv_30d) AS iv_low, MAX(atm_iv_30d) AS iv_high,
                   arg_max(atm_iv_30d,trade_date) AS iv_cur
            FROM (
                SELECT trade_date,atm_iv_30d FROM us_iv_history_daily
                WHERE underlying = ? AND isfinite(atm_iv_30d) AND atm_iv_30d>0
                ORDER BY trade_date DESC
                LIMIT 252
            ) recent
        """,
            [underlying],
        )
        if stats and stats["sample_days"]:
            lo, hi = stats["iv_low"], stats["iv_high"]
            value = round(100 * (stats["iv_cur"] - lo) / (hi - lo), 2) if hi > lo else None
            return value, stats["sample_days"], str(stats["latest_day"])[:10]
    except Exception:
        pass
    return None, 0, None


def quote_label(ctx: dict[str, Any]) -> str:
    mode = ctx.get("source_mode")
    minutes = ctx.get("delay_minutes")
    stamp = ctx.get("timestamp_et") or ctx.get("trade_date")
    if not ctx.get("spot_price"):
        return "正股价缺失"
    if mode == "historical":
        return f"历史快照 {stamp or '日期待核'}"
    if not stamp:
        return "报价时间待核"
    return (f"延迟 {minutes} 分钟 " if ctx.get("is_delayed") and minutes else "报价 ") + str(stamp)


def volatility(ctx: dict[str, Any]) -> str:
    ivr = ctx.get("ivr")
    return (
        f"{ivr:.1f}%（样本 {ctx.get('ivr_sample_days')} 日，截至 {ctx.get('ivr_date') or '日期待核'}）"
        if ivr is not None
        else "样本不足"
    )


def build_us_options_context(
    underlying: str,
    *,
    db: DuckDBClient | None = None,
    us_db: UsDuckDBClient | None = None,
    settings: Settings | None = None,
    rt: RedisRuntime | None = None,
) -> dict[str, Any]:
    """Assemble grounded US options context: spot, IVR, 3 expirations, GEX walls, Max Pain & 30m flow."""
    target_db = db or get_db()
    cfg = settings or get_settings()
    olap = us_db or get_us_duckdb(cfg)
    redis_rt = rt or get_redis_runtime(cfg)

    sym, meta = validate_pool_symbol(target_db, underlying)
    quote = get_us_quote_and_bars(
        target_db, sym, period="day", limit=30, settings=cfg, rt=redis_rt, us_db=olap
    )
    exps_payload = get_us_expirations(target_db, sym, settings=cfg, rt=redis_rt)
    expirations = exps_payload.get("expirations", [])[:3]
    primary_exp = str(expirations[0]["expiration"]) if expirations else None

    structure = get_us_gex_structure(
        target_db, sym, expiration=primary_exp, settings=cfg, rt=redis_rt, us_db=olap
    )
    flow_payload = list_us_flow(target_db, underlying=sym, limit=6, settings=cfg, rt=redis_rt)
    now = datetime.now(UTC)
    recent_flow = [
        {
            "option_symbol": ev["option_symbol"],
            "ts": ev["ts"],
            "observations": ev["observations"],
            "evidence": {"snapshot": "快照估算，方向待核", "prints": "逐笔汇总"}.get(
                ev["observations"], "来源待核"
            ),
            "option_type": ev["option_type"],
            "strike": ev["strike"],
            "expiration": ev["expiration"],
            "notional_usd": ev["notional_usd"],
            "side_sentiment": ev["side_sentiment"],
            "flow_tag": ev["flow_tag"],
            "vol_gt_oi": ev["vol_gt_oi"],
        }
        for ev in flow_payload.get("events", [])[:6]
        if (stamp := instant(ev["ts"])) and now - timedelta(minutes=30) <= stamp <= now
    ]

    spot = observed(quote.get("price"), positive=True)
    pct_chg = observed(quote.get("pct_chg"))
    ivr, ivr_sample_days, ivr_date = _compute_252d_ivr(olap, sym)

    upcoming_earnings: dict[str, Any] = {}
    recent_news: list[dict[str, Any]] = []
    try:
        upcoming_earnings = fetch_us_earnings_calendar(sym, settings=cfg, rt=redis_rt)
    except Exception:
        upcoming_earnings = {}
    try:
        recent_news = fetch_us_news(sym, limit=3, settings=cfg, rt=redis_rt)
    except Exception:
        recent_news = []

    return {
        "underlying": sym,
        "name_cn": str(meta.get("name_cn") or sym),
        "spot": spot,
        "spot_price": spot,
        "pct_chg": pct_chg,
        "ivr": ivr,
        "iv_rank_252d": ivr,
        "ivr_sample_days": ivr_sample_days,
        "ivr_date": ivr_date,
        "trade_date": quote.get("trade_date"),
        "timestamp_et": quote.get("timestamp_et"),
        "structure_date": structure.get("trade_date"),
        "structure_mode": structure.get("source_mode"),
        "structure_missing": structure.get("incomplete") or [],
        "estimated_gamma": structure.get("estimated_gamma"),
        "expirations": [
            {
                "expiration": str(e["expiration"]),
                "dte": int(e["dte"]),
                "cycle_type": str(e.get("cycle_type") or "WEEKLY"),
            }
            for e in expirations
        ],
        "call_wall": structure.get("call_wall"),
        "put_wall": structure.get("put_wall"),
        "zero_gamma_flip": structure.get("zero_gamma_flip"),
        "total_net_gex": observed(structure.get("total_net_gex")) if structure.get("has_gex") else None,
        "max_pain": structure.get("max_pain"),
        "recent_flow_30m": recent_flow,
        "upcoming_earnings": upcoming_earnings,
        "recent_news": recent_news,
        "is_delayed": bool(quote.get("is_delayed", True)),
        "delay_minutes": int(quote.get("delay_minutes", 15)),
        "source_mode": str(quote.get("source_mode") or "starter_delayed"),
    }


def format_us_analyze_prompt_context(ctx: dict[str, Any]) -> str:
    """Format full US options GEX walls, total_net_gex, expirations & 30m flow for copilot prompts."""
    sym = ctx["underlying"]
    exps = (
        ", ".join(f"{e.get('expiration')}({e.get('dte')}DTE)" for e in (ctx.get("expirations") or [])[:3])
        or "无"
    )
    flows = ctx.get("recent_flow_30m") or []
    flow_lines = (
        "; ".join(
            f"{str(f.get('option_type', '')).upper()} ${f.get('strike')}({f.get('expiration')}) "
            f"{f.get('evidence')} 名义${safe_float(f.get('notional_usd'), 0.0) / 1e3:.1f}k [{f.get('side_sentiment')}/{f.get('flow_tag')}]"
            for f in flows[:6]
        )
        or "近30分钟未收到可核对的异动"
    )
    earnings = ctx.get("upcoming_earnings") or {}
    next_earn = earnings.get("next_earnings") if isinstance(earnings, dict) else None
    if isinstance(next_earn, dict) and next_earn.get("date"):
        dte = earnings.get("days_to_earnings")
        crush_note = "（⚠️14日内财报窗口，警惕 IV Crush 风险）" if earnings.get("iv_crush_risk") else ""
        earn_line = f"{next_earn['date']}（距今 {dte} 天）{crush_note}"
    else:
        earn_line = "近期无已登记财报窗口"
    news_titles = (
        "; ".join(
            str(n.get("title") or "")[:80] for n in (ctx.get("recent_news") or [])[:3] if isinstance(n, dict)
        )
        or "暂无最新公告新闻"
    )
    return (
        f"- 标的 {sym}，{quote_label(ctx)}，参考价 {ctx.get('spot_price')}，涨跌幅百分数 {ctx.get('pct_chg')}\n"
        f"- IVR {volatility(ctx)} · 最近到期 {exps}\n"
        f"- 结构样本日 {ctx.get('structure_date')}，缺口 {ctx.get('structure_missing')}。仅引用已给出的数值，未提供的资料按缺失处理。\n"
        f"- GEX 结构：Call Wall={ctx.get('call_wall')}, Put Wall={ctx.get('put_wall')}, "
        f"Zero Gamma={ctx.get('zero_gamma_flip')}, Max Pain={ctx.get('max_pain')}, Total Net GEX={ctx.get('total_net_gex')}\n"
        f"- 财报窗口：{earn_line}\n"
        f"- 最新资讯：{news_titles}\n"
        f"- 近30分钟异动流水：{flow_lines}"
    )


def format_us_draft_prompt_context(ctx: dict[str, Any], chain: dict[str, Any], budget: float | None) -> str:
    """Format ATM-proximate calls/puts with full pricing/IV/Greeks/OI & GEX context for draft prompt."""
    spot = safe_float(ctx.get("spot_price"), 0.0)
    budget_txt = f"${budget:.0f}" if budget is not None else "自适应控仓"

    def _pick_atm(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        ordered = sorted(rows, key=lambda r: abs(safe_float(r.get("strike"), 0.0) - spot))
        return [
            {
                "occ_symbol": str(r.get("occ_symbol") or ""),
                "strike": r.get("strike"),
                "bid": r.get("bid"),
                "ask": r.get("ask"),
                "mid": r.get("mid"),
                "iv": r.get("implied_volatility") or r.get("iv"),
                "delta": r.get("delta"),
                "gamma": r.get("gamma"),
                "theta": r.get("theta"),
                "vega": r.get("vega"),
                "volume": r.get("volume"),
                "open_interest": r.get("open_interest"),
            }
            for r in ordered[:5]
        ]

    return (
        f"风险预算上限={budget_txt}；IVR={volatility(ctx)}；"
        f"Call Wall={ctx.get('call_wall')}，Put Wall={ctx.get('put_wall')}，Zero Gamma={ctx.get('zero_gamma_flip')}，Total Net GEX={ctx.get('total_net_gex')}。\n"
        f"近平值看涨合约明细：{_pick_atm(chain.get('calls') or [])}\n"
        f"近平值看跌合约明细：{_pick_atm(chain.get('puts') or [])}"
    )
