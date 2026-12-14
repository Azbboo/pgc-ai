"""Auction scenarios. Missing observations require manual assumptions and produce no automatic match."""

from __future__ import annotations

from datetime import date
from statistics import median
from typing import Any, Literal

from app.config import Settings
from app.domains.auction.time_rules import before, request_day
from app.domains.market.directory_service import normalize_symbol
from app.domains.market.pulse_fields import local_pulses
from app.domains.market.radar_service import auction_map_for_day, get_market_auction_map
from app.domains.market.sessions import now_cn, opening_limit, session_day
from app.schemas import AuctionJudgeRequest, AuctionJudgeResponse
from app.storage.duckdb_client import DuckDBClient
from app.utils.auction_observations import value_of

FactorLevel = Literal["strong", "mid", "nuke"]


def evaluate_auction_scenario(body: AuctionJudgeRequest) -> AuctionJudgeResponse:
    """The numeric ceilings are retained in the legacy response for compatibility only."""
    points = {"strong": 2, "mid": 1, "nuke": -2}
    total = sum(points[level] for level in (body.high_leader_open, body.core_undertake, body.est_turnover))
    if "nuke" in (body.high_leader_open, body.core_undertake) or total <= 0:
        return AuctionJudgeResponse(
            matched_scenario="bear",
            scenario_title="承接偏弱",
            max_position_pct=15,
            directive="所选条件中存在偏弱信号。先区分成交不足和个股分歧，再核对原计划的失效条件。",
            action_checklist=[
                "低开是否集中在少数股票",
                "核心股是否回到原观察区间",
                "已有计划的防守条件是否出现",
            ],
        )
    if total >= 5 and body.est_turnover == "strong":
        return AuctionJudgeResponse(
            matched_scenario="bull",
            scenario_title="量价同步走强",
            max_position_pct=70,
            directive="成交估计较高，两个观察对象中至少一个竞价偏强。开盘后需核对成交是否延续。",
            action_checklist=[
                "领涨股与核心股是否同步",
                "板块内有多少股票延续强势",
                "剔除少数大额成交后，判断是否仍成立",
            ],
        )
    return AuctionJudgeResponse(
        matched_scenario="base",
        scenario_title="强弱分化",
        max_position_pct=50,
        directive="三项条件尚未同时走强。可以把分歧记下来，等日内数据补齐再核实。",
        action_checklist=["差异来自价格还是成交", "是否有公告或停复牌影响", "原计划中哪些条件仍需观察"],
    )


def estimate_turnover(db: DuckDBClient, td: str) -> dict[str, Any]:
    """Compare today's observed auction with earlier sessions of similar coverage only."""
    rows = db.fetchall_dicts(
        """
      WITH volumes AS (
        SELECT trade_date,COUNT(*) AS n,SUM(auc_amt)/1e8 AS auction_yi FROM daily_auction
        WHERE trade_date<=? AND m_price>0 AND auc_vol>0 AND auc_amt>0 AND isfinite(auc_amt)
        GROUP BY trade_date ORDER BY trade_date DESC LIMIT 21
      )
      SELECT * FROM volumes ORDER BY trade_date DESC
    """,
        [td],
    )
    observed = rows[0] if rows and str(rows[0]["trade_date"])[:10] == td else {}
    count = int(observed.get("n", 0))
    amount = value_of(observed.get("auction_yi"))
    samples = []
    if count >= 1000 and amount and amount > 0:
        daily_amounts = {i["iso"]: i["amtYi"] for i in local_pulses(db, 20, until=before(td))}
        for row in rows[1:]:
            daily = value_of(daily_amounts.get(str(row["trade_date"])))
            auction = value_of(row["auction_yi"])
            if not daily or not auction or not 0 < auction < daily:
                continue
            if row["n"] >= 1000 and 0.9 <= row["n"] / count <= 1.1 and session_day(row["trade_date"]):
                samples.append(auction / daily)
    share = median(samples) if len(samples) >= 5 else None
    estimate = value_of(amount / share / 10000) if amount and share and share > 0 else None
    return {
        "count": count,
        "auction_yi": round(amount, 2) if amount else None,
        "history_days": len(samples),
        "median_share_pct": round(share * 100, 3) if share else None,
        "estimate": round(estimate, 2) if estimate else None,
    }


def compute_live_auction_factors(
    db: DuckDBClient,
    *,
    dragon_symbol: str | None = None,
    core_symbol: str | None = None,
    trade_date: str | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    leader = normalize_symbol(dragon_symbol or "")
    core = normalize_symbol(core_symbol or "")
    symbols = list(filter(None, {leader, core}))
    if trade_date:
        td = request_day(trade_date).isoformat()
        quotes = auction_map_for_day(db, td, symbols)
    else:
        quotes = get_market_auction_map(db, symbols=symbols, settings=settings)
        td = next((r["tradeDate"] for r in quotes.values()), "")
    dragon = quotes.get(leader)
    anchor = quotes.get(core) if core != leader else None
    high: FactorLevel | None = None
    undertake: FactorLevel | None = None
    turnover: FactorLevel | None = None
    if dragon:
        high = "strong" if dragon["aucPct"] >= 4.5 else "nuke" if dragon["aucPct"] <= -3.5 else "mid"
    if anchor:
        pct = anchor["aucPct"]
        score = anchor["aucStrength"]
        undertake = "nuke" if pct <= -2.5 or score < 35 else "strong" if pct >= 1.2 or score >= 68 else "mid"
    basis = (
        estimate_turnover(db, td)
        if td and td <= opening_limit(now_cn()).isoformat() and session_day(date.fromisoformat(td))
        else None
    )
    amount = basis["estimate"] if basis else None
    if amount is not None:
        turnover = "strong" if amount >= 2 else "nuke" if amount < 1.4 else "mid"
    scenario = None
    if high and undertake and turnover:
        scenario = evaluate_auction_scenario(
            AuctionJudgeRequest(high_leader_open=high, core_undertake=undertake, est_turnover=turnover)
        ).model_dump()
    return {
        "auto_detected": scenario is not None,
        "trade_date": td,
        "high_leader_open": high,
        "core_undertake": undertake,
        "est_turnover": turnover,
        "est_turnover_wan_yi": amount,
        "basis": basis,
        "dragon_auc": dragon,
        "core_auc": anchor,
        "scenario": scenario,
    }
