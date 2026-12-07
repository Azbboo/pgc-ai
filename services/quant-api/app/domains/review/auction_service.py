"""09:25 Call Auction 3-factor deterministic scenario matching & live anchor auto-fill service."""

from __future__ import annotations

from typing import Any, Literal

from app.config import Settings, get_settings
from app.domains.market.directory_service import normalize_symbol
from app.domains.market.radar_service import get_market_auction_map
from app.schemas import AuctionJudgeRequest, AuctionJudgeResponse
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float

FactorLevel = Literal["strong", "mid", "nuke"]


def evaluate_auction_scenario(body: AuctionJudgeRequest) -> AuctionJudgeResponse:
    score_map = {"strong": 2, "mid": 1, "nuke": -2}
    total = (
        score_map[body.high_leader_open]
        + score_map[body.core_undertake]
        + score_map[body.est_turnover]
    )

    if body.high_leader_open == "nuke" or body.core_undertake == "nuke" or total <= 0:
        return AuctionJudgeResponse(
            matched_scenario="bear",
            scenario_title="剧本 C · 退潮核按钮防守（空仓/冰点防守）",
            max_position_pct=15,
            directive="高标竞价核按钮或核心承接溃散！严禁抄底任何高位与后排，保留 85% 以上现金，仅观察唯一逆势活口。",
            action_checklist=[
                "撤销全部高开追涨计划，严防开盘 15 分钟踩踏",
                "对已持仓破位标的按止损价无条件纪律清仓",
                "静待 10:30 后大盘分歧出清再决定是否轻仓试错",
            ],
        )

    if total >= 5 and body.est_turnover == "strong":
        return AuctionJudgeResponse(
            matched_scenario="bull",
            scenario_title="剧本 B · 弱转强放量共振（顺势进攻主升）",
            max_position_pct=70,
            directive="高标一字/高开示范 + 核心承接强劲 + 预估成交放量！锁定早盘先手主线龙一分歧承接或容量中军回踩均价黄线加仓。",
            action_checklist=[
                "09:30—09:45 盯紧前排核心开盘承接，优先执行已锁定盯盘计划",
                "持仓沿 5 日均线格局锁仓，不轻易被盘中洗盘震出",
                "14:00 后情绪若再现高潮，严禁追买午后被动跟风补涨后排",
            ],
        )

    return AuctionJudgeResponse(
        matched_scenario="base",
        scenario_title="剧本 A · 高潮次日强分歧（去弱留强·核心回踩低吸）",
        max_position_pct=50,
        directive="情绪高潮后的良性强分歧标准剧本！坚决淘汰后排跟风，只守候主线前排真核回踩 5 日线/分时均价线低吸。",
        action_checklist=[
            "严格执行「买阴不买阳」，现价未进入回踩低吸区间前绝不提前追高 +5%",
            "单笔风险预算严控在 1.5%~2.5%，总仓位上限 <= 50%",
            "对玄学退潮与破位独苗保持零抄底红线",
        ],
    )


def compute_live_auction_factors(
    db: DuckDBClient,
    *,
    dragon_symbol: str | None = None,
    core_symbol: str | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Auto-infer 09:25 3-factor scenario levels from real auction quotes of Space Dragon & Capacity Core."""
    cfg = settings or get_settings()
    auc_map = get_market_auction_map(db, symbols=None, settings=cfg)

    d_sym = normalize_symbol(dragon_symbol or "").upper() if dragon_symbol else ""
    c_sym = normalize_symbol(core_symbol or "").upper() if core_symbol else ""

    dragon_auc = auc_map.get(d_sym) if d_sym else None
    core_auc = auc_map.get(c_sym) if c_sym else None

    # Factor 1: Space Dragon open gap
    high_leader_open: FactorLevel = "mid"
    if dragon_auc is not None:
        dp = safe_float(dragon_auc.get("aucPct"), 0.0)
        if dp >= 4.5:
            high_leader_open = "strong"
        elif dp <= -3.5:
            high_leader_open = "nuke"
        else:
            high_leader_open = "mid"

    # Factor 2: Capacity Core undertaking
    core_undertake: FactorLevel = "mid"
    if core_auc is not None:
        cp = safe_float(core_auc.get("aucPct"), 0.0)
        cs = int(core_auc.get("aucStrength") or 50)
        if cp >= 1.2 or cs >= 68:
            core_undertake = "strong"
        elif cp <= -2.5 or cs < 35:
            core_undertake = "nuke"
        else:
            core_undertake = "mid"

    # Factor 3: Estimated full-market turnover (scaled from call-auction turnover or latest market_pulse_daily)
    total_auc_yi = sum(safe_float(v.get("aucAmtYi"), 0.0) for v in auc_map.values())
    est_turnover_wan_yi = 0.0
    if total_auc_yi >= 30.0 and len(auc_map) >= 1000:
        est_turnover_wan_yi = round((total_auc_yi / 0.0125) / 10000.0, 2)
    else:
        latest_t = db.fetch_scalar(
            "SELECT turnover_yi FROM market_pulse_daily ORDER BY trade_date DESC LIMIT 1"
        )
        est_turnover_wan_yi = round(safe_float(latest_t, 16500.0) / 10000.0, 2)

    est_turnover: FactorLevel = (
        "strong" if est_turnover_wan_yi >= 2.0 else ("nuke" if est_turnover_wan_yi < 1.4 else "mid")
    )

    judge = evaluate_auction_scenario(
        AuctionJudgeRequest(
            high_leader_open=high_leader_open,
            core_undertake=core_undertake,
            est_turnover=est_turnover,
        )
    )
    return {
        "auto_detected": bool(dragon_auc or core_auc),
        "high_leader_open": high_leader_open,
        "core_undertake": core_undertake,
        "est_turnover": est_turnover,
        "est_turnover_wan_yi": est_turnover_wan_yi,
        "dragon_auc": dragon_auc,
        "core_auc": core_auc,
        "scenario": judge.model_dump(),
    }
