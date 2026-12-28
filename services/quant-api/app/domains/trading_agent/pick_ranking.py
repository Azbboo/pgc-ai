"""Rank eligible records before applying a display or persistence limit."""

import json
from typing import Any

from app.engines.strategy_arena.board_scale import board_scale_for_symbol
from app.utils.market_symbols import normalize_symbol
from app.utils.math_safe import safe_float

_GRADE_ORDER = {"S": 0, "A": 1, "B": 2, "AVOID": 3}


def visible_picks(db, rows, *, user_id: str | None = None, symbol: str = "", market: str = "CN_A"):
    """Input is ordered by run recency, grade, score and pick_id. Keep that precedence."""
    if not rows:
        return []
    hidden = set()
    if user_id is not None:
        dates = [r["trade_date"] for r in rows]
        hidden = {
            (str(r["trade_date"])[:10], normalize_symbol(r["symbol"], market))
            for r in db.fetchall_dicts(
                """SELECT trade_date, symbol FROM user_agent_sync_log
                   WHERE user_id=? AND status='DISMISSED' AND trade_date BETWEEN ? AND ?""",
                [user_id.strip(), min(dates), max(dates)],
            )
        }
    unique = {}
    for row in rows:
        sym = normalize_symbol(row["symbol"], market)
        key = str(row["trade_date"])[:10], sym
        if sym and (not symbol or symbol == sym) and key not in hidden:
            unique.setdefault(key, {**row, "symbol": sym})
    return list(unique.values())


def best_picks(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    unique = {}
    for row in sorted(
        rows,
        key=lambda r: (
            _GRADE_ORDER.get(r.get("grade"), 4),
            -safe_float(r.get("composite_score")),
            str(r.get("symbol") or "").upper(),
        ),
    ):
        sym = str(row.get("symbol") or "").strip().upper()
        if sym:
            unique.setdefault((str(row.get("trade_date"))[:10], sym), {**row, "symbol": sym})
    return list(unique.values())


TREND = "TREND_BREAKOUT"
DIP = "PULLBACK_DIP"
RELAY = "BOARD_RELAY"
EARLY_LURK = "EARLY_LURK"
WAVE2_REIGNITE = "WAVE2_REIGNITE"
LATENT = {EARLY_LURK, WAVE2_REIGNITE}
SETUP_LABELS = {WAVE2_REIGNITE: "二波重启", EARLY_LURK: "初动潜伏", TREND: "趋势首动", DIP: "分歧低吸", RELAY: "前排接力"}
_FAVORABLE = {"启动", "发酵", "修复", "主升", "顺风", "试错", "startup", "start", "ferment", "repair"}
_DEFENSIVE = {"退潮", "冰点", "ebb", "freezing", "ice"}
Row = dict[str, Any]


def breakout_ceiling(symbol: str) -> float:
    return 14.5 if symbol.startswith(("300", "301", "688", "43", "83", "87", "92")) else 7.8


def _setup_data(row: Row) -> Row:
    facts = row.get("quant_facts") or row.get("quant_facts_json") or {}
    if isinstance(facts, str):
        try:
            facts = json.loads(facts)
        except ValueError:
            facts = {}
    if not isinstance(facts, dict):
        return row
    data = {**facts, **row}
    setup = row.get("setup_type")
    if not isinstance(setup, str) or setup not in SETUP_LABELS:
        data["setup_type"] = facts.get("setup_type")
    return data


def is_quasi_watch(data: Row) -> bool:
    return bool(data.get("quasi_zt_watch") and not safe_float(data.get("boards"))
                and board_scale_for_symbol(str(data.get("symbol") or "")) == 2
                and "ST" not in str(data.get("name") or "").upper())


def infer_setup_type(row: Row) -> str:
    """A strong unsealed move shares the same risk quota as a sealed leader."""
    data = _setup_data(row)
    if is_quasi_watch(data):
        return RELAY
    if data.get("latent_wave") in ("WAVE1", "WAVE2") and safe_float(data.get("turnover_yi")) >= 1.0:
        return WAVE2_REIGNITE if data["latent_wave"] == "WAVE2" else EARLY_LURK
    setup = data.get("setup_type")
    if isinstance(setup, str) and setup in SETUP_LABELS:
        return setup
    symbol = str(row.get("symbol") or "")
    threshold = (
        29.5
        if symbol.startswith(("43", "83", "87", "92"))
        else (19.5 if symbol.startswith(("300", "301", "688")) else 9.7)
    )
    pct = safe_float(data.get("pct_chg"))
    if safe_float(data.get("boards")) >= 1 or (
        pct >= threshold and "ST" not in str(row.get("name") or "").upper()
    ):
        return RELAY
    if (
        data.get("early_ignition_subtheme")
        and data.get("ret_5d") is not None
        and (
            safe_float(data["ret_5d"]) <= 15
            and safe_float(data.get("turnover_yi")) >= 1.0
            and safe_float(data.get("price"))
            >= max(safe_float(data.get("ma5")), safe_float(data.get("ma10")))
            > 0
            and (data.get("strategy_cluster") or data.get("us_confirmation") or data.get("positive_catalyst"))
        )
    ):
        return EARLY_LURK
    ma10 = safe_float(data.get("ma10"))
    if (
        data.get("had_recent_zt_5d")
        or data.get("pullback_candidate")
        or (
            safe_float(data.get("ret_5d")) >= 6
            and -4.5 <= pct <= 3.5
            and ma10 > 0
            and safe_float(data.get("price")) >= ma10 * 0.98
        )
    ):
        return DIP
    return TREND


def setup_fields(row: Row) -> dict[str, str]:
    setup = infer_setup_type(row)
    reasons = {
        WAVE2_REIGNITE: "回调降温后再度转强，观察承接能否持续",
        EARLY_LURK: "细分方向初动，观察回踩五日线承接与十日线支撑",
        TREND: "观察趋势延续与回踩时的量价承接",
        DIP: "观察强势股分歧后能否守住短期均线",
        RELAY: "前排接力只观察分歧转强，避免追高",
    }
    watch = setup == RELAY and is_quasi_watch(_setup_data(row))
    if setup in LATENT and (reason := _setup_data(row).get("latent_reason")):
        reasons[setup] = reason
    if watch:
        reasons[RELAY] = "主线强攻未封板，禁止追高，仅观察次日竞价承接或回踩五日线分歧低吸"
    if setup == DIP and row.get("had_recent_zt_5d"):
        reasons[DIP] = "前五个交易日曾封板，观察回踩均线后的承接"
    if setup == TREND and row.get("resonance_sector"):
        reasons[TREND] = f"所属「{row['resonance_sector']}」主线共振，观察回踩承接"
    return {
        "setup_type": setup,
        "setup_label": SETUP_LABELS[setup],
        "setup_reason": reasons[setup] if watch or setup in LATENT else str(row.get("setup_reason") or reasons[setup]),
    }


def select_balanced_picks(
    rows: list[Row],
    *,
    max_picks: int = 8,
    emotion_stage: str = "混沌",
) -> list[Row]:
    """Reserve non-limit-up slots first. Never backfill from the relay queue."""
    if max_picks <= 0:
        return []
    ranked = [r for r in best_picks(rows) if r.get("grade") != "AVOID"]
    groups: dict[str, list[Row]] = {TREND: [], DIP: [], RELAY: [], EARLY_LURK: []}
    for row in ranked:
        setup = infer_setup_type(row)
        groups[EARLY_LURK if setup in LATENT else setup].append(row)

    # Reserve one trend observation for the leading independently corroborated
    # cluster. It still needs an A/S grade and cannot consume the early quota.
    def cluster_order(r):
        facts = r.get("quant_facts") or {}
        if (
            isinstance(facts, dict)
            and facts.get("strategy_cluster")
            and facts.get("has_catalyst_resonance")
            and r.get("grade") in ("S", "A")
            and safe_float(r.get("composite_score")) >= 80
            and safe_float(facts.get("pct_chg")) >= 1.2
        ):
            return facts.get("cluster_rank") or 99
        return 100

    if max_picks >= 5 and groups[TREND]:
        featured = min(groups[TREND], key=cluster_order)
        if cluster_order(featured) < 100:
            groups[TREND].remove(featured)
            groups[TREND].insert(0, featured)
    stage = str(emotion_stage).strip().lower()
    cap = 0 if stage in _DEFENSIVE else 2 if stage in _FAVORABLE else 1
    # Alternate the first slots for smaller member requests as well.
    first, second = (DIP, TREND) if not cap else (TREND, DIP)
    selected = []
    for i in range(4):
        tracks = (first, second, EARLY_LURK) if i < 2 else (first, second)
        for track in tracks:
            if i < len(groups[track]) and len(selected) < 8 - cap:
                selected.append(groups[track][i])
    selected.extend(groups[RELAY][:cap])

    def identity(row: Row) -> tuple[str, str]:
        return str(row.get("trade_date"))[:10], row["symbol"]

    chosen = {identity(r) for r in selected}
    # Legacy runs without wave evidence retain their original backfill behaviour.
    has_waves = any(
        _setup_data(r).get("latent_wave") or infer_setup_type(r) == WAVE2_REIGNITE
        for r in groups[EARLY_LURK]
    )
    reserved = LATENT | {RELAY} if has_waves else {RELAY}
    for row in ranked:
        if len(selected) >= max_picks:
            break
        if identity(row) not in chosen and infer_setup_type(row) not in reserved:
            selected.append(row)
    return best_picks(selected[:max_picks])
