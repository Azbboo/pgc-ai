"""Rank only dated evidence. Build the complete exclusion set before limiting display rows."""
from __future__ import annotations

from collections import defaultdict

from app.domains.market.pulse_fields import observed
from app.domains.market.sessions import recent_sessions
from app.domains.review.panoramic.lhb_loader import Row, eligible
from app.engines.anomaly_space_engine import detect_board_spec
from app.engines.anomaly_urgency import anomaly_urgency
from app.storage.duckdb_client import DuckDBClient
from app.utils.market_symbols import normalize_symbol
from app.utils.math_safe import safe_float

STRATEGIES = {
    "trend_core_dip_v2": "趋势中军低吸", "mainline_leader_dip": "主线龙头回踩",
    "inst_vcp_breakout": "机构缩量突破", "chan_structure_buy": "缠论结构买点",
    "breakout_pullback_vcp": "突破回踩缩量",
}
ACTIONS = {
    "A": ("明早 09:25 核对竞价承接，高开超过 5% 不追", "跌破今日低点或五日线则放弃"),
    "B": ("回踩五日线时看缩量企稳，等买盘回补", "放量跌破支撑且无法收回则放弃"),
    "C": ("仅作次日 09:25 竞价 +1%~+4.5% 温和放量弱转强观察，绝不追大高开", "竞价转弱低开或尾段砸盘即刻放弃"),
}
STANCE = {
    "ice": "冰点期降低接力仓位，先看跌停家数能否收窄。",
    "ebb": "退潮期降低接力仓位，优先核对风险，少做高位接力。",
    "diverge": "分歧期控制仓位，等核心股回踩确认承接。",
    "climax": "高潮期防一致转分歧，不追高位加速。",
    "start": "启动期轻仓观察，等量能与领涨方向确认。",
    "ferment": "发酵期聚焦主线，结合板块扩散决定仓位。",
}


def _active_versions(db: DuckDBClient) -> dict[str, str]:
    try:
        rows = db.fetchall_dicts(
            "SELECT strategy_id, version_id FROM strategy_versions WHERE status = 'ACTIVE'"
        )
    except Exception:
        return {}
    return {str(r["strategy_id"]): str(r["version_id"]) for r in rows if r.get("strategy_id") and r.get("version_id")}


def _strategies(db: DuckDBClient, day: str) -> list[Row]:
    # The outcome table supplies membership only. Scores are fixed at selection time.
    active = _active_versions(db)
    rows = db.fetchall_dicts(
        """SELECT o.symbol, o.strategy_id, o.version_id, p.name, p.industry, p.entry_close AS close, p.pct_chg
           FROM strategy_pick_outcomes o LEFT JOIN strategy_daily_picks p
           USING (trade_date, version_id, strategy_id, symbol)
           WHERE o.trade_date = ? AND o.strategy_id IN (SELECT unnest(?::VARCHAR[]))
           ORDER BY p.score DESC NULLS LAST, o.symbol, o.strategy_id, o.version_id""",
        [day, list(STRATEGIES)],
    )
    if not active:
        return rows
    return [r for r in rows if (vid := active.get(r["strategy_id"])) is None or r.get("version_id") == vid]


def _windows(db: DuckDBClient, day: str, candidates: dict[str, Row]) -> tuple[dict[str, str], dict[str, float]]:
    """Batch at most 40 names. Rebase on each reference close, never bridge missing sessions."""
    days = recent_sessions(day, 10)
    if not candidates or len(days) < 5:
        return {}, {}
    series = defaultdict(dict)
    for table in ("screener_daily_snapshot", "daily_quotes"):
        wanted = [s for s in list(candidates)[:40] if len(series[s]) < len(days)]
        if not wanted:
            break
        bars = db.fetchall_dicts(
            f"""SELECT symbol, trade_date, close, prev_close FROM {table}
                WHERE trade_date BETWEEN ? AND ? AND symbol IN (SELECT unnest(?::VARCHAR[]))
                AND close>0 AND prev_close>0 AND isfinite(close) AND isfinite(prev_close)""",
            [days[0], day, wanted],
        )
        source = defaultdict(dict)
        for r in bars:
            source[r["symbol"]][str(r["trade_date"])[:10]] = r
        for sym, rows in source.items():
            if len(rows) > len(series[sym]):
                series[sym] = rows
    alerts, five = {}, {}
    for sym, rows in series.items():
        if not all(d in rows for d in days[-5:]):
            continue
        price = rows[day]["close"]
        bars = []
        for d in reversed(days):
            if d not in rows:
                break
            bars.append({"close": price, "bench_pct": 0})
            price *= rows[d]["prev_close"] / rows[d]["close"]
            if len(bars) == 5 and price > 0:
                five[sym] = (rows[day]["close"] / price - 1) * 100
        if len(bars) < 10 or price <= 0:
            continue
        spec = detect_board_spec(sym, candidates[sym].get("name") or "")
        gain = (rows[day]["close"] / price - 1) * 100
        urgency = anomaly_urgency(spec, bars[::-1], "SIMPLE", 0, room_pct=spec.severe_10d_pct - gain)
        if urgency["urgency_level"] == "CRITICAL_SEVERE":
            alerts[sym] = f"近10日累计上涨 {gain:.1f}%，按不扣指数涨幅估算，已接近或触及严重异动红线。"
    return alerts, five


def build_focus_watchlist(
    db: DuckDBClient, target_td: str, *, capital_camps: Row, flows: dict[str, Row], stage_key: str,
    mainlines: list[Row], space_dragons: list[Row], snap_by_sym: dict[str, Row], dir_map: dict[str, Row],
    broken_board_watch: list[Row], noodle_warnings: Row, sealed: dict[str, Row],
) -> Row:
    def stock(row: Row) -> Row:
        sym = normalize_symbol(row["symbol"])
        snapshot, directory = snap_by_sym.get(sym, {}), dir_map.get(sym, {})
        return dict(symbol=sym, code=sym.split(".")[0],
                    name=snapshot.get("name") or row.get("name") or directory.get("name") or sym.split(".")[0],
                    industry=directory.get("industry") or snapshot.get("industry") or row.get("industry") or "—",
                    close=observed(snapshot.get("close"), row.get("close"), positive=True),
                    pct_chg=observed(snapshot.get("pct_chg"), row.get("pct_chg"), row.get("break_day_pct")))

    avoid: dict[str, Row] = {}

    def exclude(row: Row, tag: str, reason: str) -> None:
        info = stock(row)
        sym = info["symbol"]
        if eligible(sym, info["name"]):
            avoid.setdefault(sym, dict(**info, tags=[tag], reason=reason, risk_line="明日禁止接力，等待风险解除。"))

    for r in capital_camps["capital_traps"]:
        if r["trap_type"] in ("LASA_CROWD", "FAKE_INST"):
            exclude(r, r["trap_label"], r["evidence"])
    for r in noodle_warnings["limit_downs_and_nukes"]:
        exclude(r, r["risk_tag"], r["trap_reason"])
    for r in noodle_warnings["broken_boards"]:
        if r["risk_tag"] == "炸板大面":
            exclude(r, r["risk_tag"], r["trap_reason"])
    for r in noodle_warnings["deep_retrace_traps"]:
        exclude(r, "冲高回落", r["trap_reason"])
    for r in broken_board_watch:
        if r.get("risk_flag"):
            exclude(r, r["risk_flag"], r["shape_tag"])

    a, b, c, cores = [], [], [], []
    for group, tag in (("resonance_locks", "机构游资共振"), ("multi_day_accumulations", "多日加仓")):
        for row in capital_camps[group]:
            a.append((row, tag, row["evidence"]))
    for theme in mainlines[:4]:
        for row in theme["roles"]:
            sym, role = row["symbol"], row["role"]
            if role == "容量中军" and 0 <= row["pct_chg"] <= 6.5:
                cores.append(row)
            if row.get("is_break") or sealed.get(sym, {}).get("open_times"):
                c.append((row, "主线分歧", f"{theme['theme_name']} · {role}，盘中开板。"))
            if role not in ("点火先锋", "空间高度", "容量中军", "助攻前排"):
                continue
            net = flows.get(sym, {}).get("net", {})
            value = net.get("INST", 0) + net.get("HOT_HIGH", 0)
            if value > 0:
                a.append((row, role, f"{theme['theme_name']}，真机构与高可信游资合计净买 {value:.0f} 万。"))
    for row in _strategies(db, target_td):
        label = STRATEGIES[row["strategy_id"]]
        b.append((row, label, f"当日入选「{label}」，核对回踩支撑。"))
    c = [(r, r["shape_tag"], f"当日{r['shape_tag']}，留意竞价承接。") for r in broken_board_watch] + c

    candidates = {}
    for row in [*space_dragons, *cores, *(r for r, _, _ in a), *(r for r, _, _ in c[:10]), *(r for r, _, _ in b), *(r for r, _, _ in c)]:
        info = stock(row)
        sym = info["symbol"]
        if sym not in avoid and eligible(sym, info["name"]):
            candidates.setdefault(sym, info)
        if len(candidates) == 40:
            break
    danger, five = _windows(db, target_td, candidates)
    for sym, reason in danger.items():
        exclude(candidates[sym], "严重异动预警", reason)
    if cores:
        inflow = db.fetchall_dicts(
            """SELECT symbol, main_net_yi FROM stock_capital_flow_daily WHERE trade_date = ?
               AND symbol IN (SELECT unnest(?::VARCHAR[])) AND main_net_yi > 0 AND isfinite(main_net_yi)
               ORDER BY main_net_yi DESC, symbol""", [target_td, [r["symbol"] for r in cores]],
        )
        for row in inflow:
            sym = row["symbol"]
            if sym in five and five[sym] < 20:
                b.append((candidates[sym], "主线中军", f"近5日 {five[sym]:+.1f}%，主力净流入 {row['main_net_yi']:.2f} 亿。"))

    locked = {r["symbol"] for r in space_dragons if r["seal_quality"] == "一字加速"}
    seen = set(avoid)
    result = {"avoid_zone": list(avoid.values())[:6]}
    for tier, items, limit in (("A", a, 5), ("B", b, 5), ("C", c, 4)):
        rows = []
        anchor, risk = ACTIONS[tier]
        for row, tag, evidence in items:
            sym = normalize_symbol(row["symbol"])
            if sym in seen or sym not in candidates:
                continue
            quote = snap_by_sym.get(sym, {})
            flat = quote.get("high") and quote["high"] == quote.get("low") and safe_float(quote.get("pct_chg")) > 0
            if tier == "A" and (sym in locked or flat):
                continue
            seen.add(sym)
            rows.append(dict(**candidates[sym], tier=tier, badges=[tag], evidence=evidence, watch_anchor=anchor, risk_line=risk))
            if len(rows) == limit:
                break
        result[f"tier_{tier.lower()}"] = rows
    result["summary"] = dict(tier_a_count=len(result["tier_a"]), tier_b_count=len(result["tier_b"]),
                             tier_c_count=len(result["tier_c"]), avoid_count=len(result["avoid_zone"]),
                             emotion_stance=STANCE.get(stage_key, "情绪记录不足，暂以观察为主。"))
    return result
