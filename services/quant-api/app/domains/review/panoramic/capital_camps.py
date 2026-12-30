"""Capital attribution from all dated, verified rows before any display limits."""
from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any

from app.domains.market.pulse_fields import observed
from app.domains.review.panoramic.dragon_tiger import _build_dragon_tiger_section
from app.domains.review.panoramic.lhb_loader import (
    Row,
    local_lhb,
    read_batch,
    unique_seats,
    verified_feed,
    verified_symbols,
)
from app.domains.sector.sector_source import CAUSAL_SECTOR_SQL
from app.domains.strategy.seat_profiles import is_dominant_fake_inst
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_div

CAMPS = {
    "INST": ("真机构", "optic", "仅计通过金额与双边交易核验的机构席位。"),
    "NORTH": ("北向通道", "purple", "仅统计龙虎榜中的股通席位。"),
    "HOT_HIGH": ("高可信游资", "up", "仅统计金额与交易特征相符的游资席位。"),
    "QUANT": ("量化·假机构", "gold", "含混居席位和疑似机构日内对倒，留意次日兑现。"),
    "LASA": ("拉萨散户", "down", "留意散户集中接盘后的次日承接。"),
}


def _camp(s: Row) -> str | None:
    role, grade = s["role_type"], s["auth_grade"]
    if role == "QUANT" or grade == "MIXED_QUANT":
        return "QUANT"
    if role in ("NORTH", "LASA"):
        return role
    if grade == "HIGH":
        return {"HOT": "HOT_HIGH", "INST": "INST"}.get(role)
    return None


def stock_flows(stocks: list[Row]) -> dict[str, Row]:
    result = {}
    for stock in stocks:
        sym = stock["symbol"]
        buys, sells = stock["buy_seats"], stock["sell_seats"]
        if not (buys or sells):
            continue
        distinct = unique_seats(sym, buys, sells)
        grouped = defaultdict(list)
        for seat in distinct:
            if key := _camp(seat):
                grouped[key].append(seat)
        net = {key: sum(s["net_wan"] for s in grouped[key]) for key in CAMPS}
        result[sym] = dict(
            stock=stock,
            grouped=grouped,
            net=net,
            distinct_seats=distinct,
            buy_side_count=len(buys),
        )
    return result


def _card(key: str, flows: dict[str, Row], themes: dict[str, str]) -> Row:
    label, tone, note = CAMPS[key]
    buy = sell = net = 0.0
    sectors = Counter()
    representatives = []
    for sym, flow in flows.items():
        seats = flow["grouped"][key]
        if not seats:
            continue
        st = flow["stock"]
        bought = sum(r["buy_wan"] for r in seats)
        buy += bought
        sell += sum(r["sell_wan"] for r in seats)
        value = flow["net"][key]
        net += value
        sector = themes.get(sym) or st["industry"]
        if sector not in ("A股", "核心板块", "—") and bought > 0:
            sectors[sector] += bought
        representatives.append(dict(symbol=sym, code=st["code"], name=st["name"],
                                    pct_chg=st["pct_chg"] if st["close"] else None,
                                    net_yi=round(value / 10000, 2), tag=seats[0]["trader_name"] or label))
    representatives.sort(key=lambda r: (-abs(r["net_yi"]), r["symbol"]))
    return dict(camp_key=key, camp_label=label, tone=tone, buy_yi=round(buy / 10000, 2),
                sell_yi=round(sell / 10000, 2), net_yi=round(net / 10000, 2),
                stock_count=len(representatives), top_themes=[s for s, _ in sectors.most_common(3)],
                top_stocks=representatives[:3], note=note)


def _dominant(cards: list[Row], present: bool) -> tuple[str, str]:
    if not present:
        return "当日暂无龙虎榜数据", "当日龙虎榜席位尚未归档（盘后 17:15 左右更新）"
    inst, north, hot, quant, _ = [c["net_yi"] for c in cards]
    style = "存量分歧观望"
    if quant > max(0, hot, inst, north):
        style = "量化轮动防砸"
    elif min(inst, hot) > 0:
        style = "机构游资共振"
    elif inst > 0:
        style = "机构趋势主导"
    elif hot > 0:
        style = "游资情绪主导"
    return style, f"龙虎榜真机构净额 {inst:+.2f} 亿，高可信游资 {hot:+.2f} 亿，量化及疑似假机构 {quant:+.2f} 亿。"


def _top_by_net(rows: list[Row], limit: int) -> list[Row]:
    rows.sort(key=lambda r: (-r["total_wan"], r["symbol"]))
    return [{k: v for k, v in row.items() if k != "total_wan"} for row in rows[:limit]]


def _accumulations(
    db: DuckDBClient, today: dict[str, Row],
    prior_aliases: dict[str, list[Row]], dir_map: dict[str, Row], snap: dict[str, Row],
    *, aliases_available: bool, signals: dict[str, Row] | None = None,
) -> list[Row]:
    if not today:
        return []
    days = [today]
    for td, dated in prior_aliases.items():
        stocks, seats = local_lhb(db, td)
        detail = _build_dragon_tiger_section(
            td, stocks, seats, [], dir_map, dated, untrimmed=True, aliases_available=aliases_available,
        )
        verified = verified_symbols(*read_batch(db, td)) & verified_feed(stocks, seats, archived=True)
        prior = stock_flows(detail["listed_stocks"])
        for sym, flow in prior.items():
            flow["seats_verified"] = aliases_available and sym in verified
        days.append(prior)
    result = []
    for sym in sorted(today):
        totals = [
            day[sym]["net"] if aliases_available and day.get(sym, {}).get("seats_verified") else None
            for day in days
        ]
        values = [r["INST"] + r["NORTH"] if r is not None else None for r in totals]
        today[sym]["institutional_days"] = values + [None] * (3 - len(values))
        if len(values) != 3 or None in values:
            continue
        if signals is not None:
            signals.setdefault(sym, {})["three_day_buy"] = all(v > 0 for v in values)
        n = sum(v > 0 for v in values)
        total = sum(values)
        if n < 2 or total < 3000 or values[0] <= -1500:
            continue
        st = today.get(sym, {}).get("stock", {})
        quote = snap.get(sym) or st
        if not quote:
            continue
        tags = [CAMPS[k][0] for k in ("INST", "NORTH") if sum(r.get(k, 0) for r in totals) > 0]
        result.append(dict(
            symbol=sym, code=sym.split(".")[0], name=quote.get("name") or sym,
            industry=quote.get("industry") or dir_map.get(sym, {}).get("industry") or "—",
            days_count=n, camp_tags=tags, cum_net_yi=round(total / 10000, 2),
            today_net_yi=round(values[0] / 10000, 2) if sym in today else None,
            pct_chg=observed(quote.get("pct_chg")) if quote.get("close") else None,
            close=observed(quote.get("close"), positive=True),
            evidence=f"近{len(days)}个龙虎榜日，{'、'.join(tags)}有{n}天净买，累计 {total / 10000:+.2f} 亿。",
            total_wan=total,
        ))
    if signals is not None:
        for row in result:
            signals.setdefault(row["symbol"], {})["multi_day_accumulations"] = [row["evidence"]]
    return _top_by_net(result, 8)


def _resonance_and_traps(flows: dict[str, Row], signals: dict[str, Row] | None = None) -> tuple[list[Row], list[Row]]:
    locks, traps = [], []
    for sym, flow in flows.items():
        st, grouped, net = flow["stock"], flow["grouped"], flow["net"]
        base = dict(symbol=sym, code=st["code"], name=st["name"], pct_chg=st["pct_chg"] if st["close"] else None)
        buys = st["buy_seats"][:5]
        inst, hot = net["INST"], net["HOT_HIGH"]
        traders = list(dict.fromkeys(s["trader_name"] for s in grouped["HOT_HIGH"] if s["net_wan"] > 0))
        lasa = st["lasa_seat_count"]
        flow["resonance"] = bool(inst >= 1500 and traders and hot > 0 and lasa < 2 and net["LASA"] < inst + hot)
        if flow["resonance"]:
            locks.append(dict(**base, industry=st["industry"], close=observed(st["close"], positive=True),
                              inst_net_yi=round(inst / 10000, 2), hot_net_yi=round(hot / 10000, 2),
                              hot_traders=traders, total_wan=inst + hot,
                              evidence=f"真机构净买 {inst / 10000:.2f} 亿，{'、'.join(traders)}等游资净买 {hot / 10000:.2f} 亿。"))

        def warn(kind: str, label: str, wan: float, evidence: str, base: Row = base) -> None:
            traps.append(dict(**base, trap_type=kind, trap_label=label, amount_yi=round(wan / 10000, 2), evidence=evidence))

        fake = [s for s in grouped["QUANT"] if s["role_type"] == "INST"]
        if fake:
            distinct_seats = flow.get("distinct_seats")
            if distinct_seats is None:
                distinct_seats = unique_seats(sym, st["buy_seats"], st["sell_seats"])
            buy_cnt = flow.get("buy_side_count", len(st["buy_seats"]))
            if is_dominant_fake_inst(
                distinct_seats,
                buy_side_count=buy_cnt,
                real_inst_net=inst,
                real_hot_net=hot,
            ):
                b, s = (sum(x[k] for x in fake) for k in ("buy_wan", "sell_wan"))
                warn("FAKE_INST", "疑似假机构做差价", b, f"机构席位同日买 {b:.0f} 万、卖 {s:.0f} 万，警惕对倒。")
            else:
                note = "卖榜小额机构做T（未主导）"
                if signals is not None:
                    signals.setdefault(sym, {}).setdefault("seat_notes", []).append(note)
                tags = st.get("hot_money_tags")
                if isinstance(tags, list) and note not in tags:
                    tags.append(note)
        if buys:
            first = buys[0]["buy_wan"]
            ratio = safe_div(first, sum(x["buy_wan"] for x in buys))
            if ratio >= 0.45 and not any(_camp(x) in ("INST", "HOT_HIGH") and x["net_wan"] > 0 for x in buys[1:]):
                warn("SOLO_BUY1", "买一独大", first, f"买一 {first:.0f} 万，占买榜 {ratio:.0%}，防次日集中兑现。")
        if inst <= 0 and hot <= 0:
            quant = sum(x["buy_wan"] for x in grouped["QUANT"])
            if quant >= 2000:
                warn("QUANT_DOM", "量化主导", quant, f"量化及混居席位买入 {quant:.0f} 万，警惕一日游。")
            if lasa >= 2:
                amount = st["lasa_buy_wan"]
                warn("LASA_CROWD", "拉萨集中接盘", amount, f"拉萨 {lasa} 席买入 {amount:.0f} 万，缺少主力承接。")
    traps.sort(key=lambda r: (-r["amount_yi"], r["symbol"]))
    if signals is not None:
        for key, rows in (("resonance_locks",locks),("capital_traps",traps)):
            for row in rows:
                signals.setdefault(row["symbol"], {}).setdefault(key, []).append(row["evidence"])
    return _top_by_net(locks, 6), traps


def _sectors(db: DuckDBClient, day: str) -> tuple[bool, list[Row]]:
    funds = db.fetchall_dicts(
        """SELECT sub_sector_name, sum(est_net_inflow_yi) AS net FROM etf_daily_flow
           WHERE trade_date = ? GROUP BY sub_sector_name""", [day],
    )
    by_name = {r["sub_sector_name"]: observed(r["net"]) for r in funds if r["sub_sector_name"]}
    sectors = db.fetchall_dicts(
        f"""SELECT sector_name, level, mf_net_yi, mf_net_5d_yi, rs_5d_pct, red_ratio_pct
           FROM sector_universe_daily WHERE {CAUSAL_SECTOR_SQL} AND trade_date = ? AND level IN ('CONCEPT', 'INDUSTRY')
           AND mf_net_yi > 0 AND mf_net_5d_yi > 0 AND isfinite(mf_net_yi) AND isfinite(mf_net_5d_yi)
           ORDER BY mf_net_yi DESC, mf_net_5d_yi DESC, sector_code LIMIT 5""", [day],
    )
    for row in sectors:
        row["etf_net_yi"] = by_name.get(row["sector_name"])
        for key in ("mf_net_yi", "mf_net_5d_yi", "rs_5d_pct", "red_ratio_pct", "etf_net_yi"):
            value = observed(row[key])
            row[key] = round(value, 2) if value is not None else None
    return bool(funds), sectors


def build_capital_camps(
    db: DuckDBClient, target_td: str, flows: dict[str, Row],
    prior_aliases: dict[str, list[Row]], mainlines: list[Row], mem_map: dict[str, list[str]],
    dir_map: dict[str, Row], snap_by_sym: dict[str, Row], *, aliases_available: bool,
) -> dict[str, Any]:
    themes = {}
    for theme in mainlines:
        for sym in [*mem_map.get(theme["theme_symbol"], []), *(r["symbol"] for r in theme["roles"])]:
            themes.setdefault(sym, theme["theme_name"])
    cards = [_card(key, flows, themes) for key in CAMPS]
    style, summary = _dominant(cards, bool(flows))
    # A per-symbol lookup must not inherit the public leaderboard display limits.
    signals: dict[str, Row] = {}
    locks, traps = _resonance_and_traps(flows,signals)
    accumulations = _accumulations(
        db, flows, prior_aliases, dir_map, snap_by_sym,
        aliases_available=aliases_available, signals=signals,
    )
    etf, sectors = _sectors(db, target_td)
    return dict(data_date=target_td, has_lhb_data=bool(flows), has_etf_flow=etf,
                dominant_style=style, dominant_summary=summary, camps=cards,
                stock_net_wan={sym: f["net"] for sym, f in flows.items()},
                stock_signals=signals, multi_day_accumulations=accumulations,
                resonance_locks=locks, sector_money_resonance=sectors, capital_traps=traps)
