"""Merge private plan sources in priority order. Never implicitly link legacy entries to a book."""

import json
import re
from datetime import UTC, datetime

from fastapi import HTTPException

from app.domains.monitor import quota_order
from app.storage.duckdb_client import DuckDBClient
from app.utils.auction_observations import value_of
from app.utils.market_symbols import normalize_symbol

from .plan_versions import _snapshot
from .today_desk_quotes import price


def label(tag: str | None) -> str:
    raw = str(tag or "").strip().lower()
    if raw == "ai":
        return "AI精选"
    for title, tokens in (
        ("09:25竞价", ("竞价", "auction", "0925")),
        ("选股雷达", ("选股", "雷达", "screener", "radar", "scanner")),
        ("复盘观察", ("复盘观察", "sop")),
        ("复盘简报", ("复盘", "brief", "recap", "review", "summary")),
        ("AI精选", ("ai精选", "agent", "智能", "参谋", "ai_")),
        ("产业全景", ("产业全景", "atlas")),
        ("连板梯队", ("连板梯队", "echelon")),
        ("板块研究", ("板块", "theme")),
        ("今日总览", ("今日总览", "today")),
        ("手动秒加", ("手动", "manual", "quick", "快览", "自选")),
        ("核心计划", ("核心计划", "slot")),
        ("个股研究", ("研究", "研选", "research")),
    ):
        if any(token in raw for token in tokens):
            return title
    return str(tag).strip() if re.fullmatch(r"[\u4e00-\u9fff]{2,12}", raw) else "个股研究"


def decode(raw, default):
    try:
        obj = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        raise HTTPException(409, "观察记录格式有误，请先核对原始记录") from None
    if obj is None:
        return default
    if not isinstance(obj, type(default)):
        raise HTTPException(409, "观察记录格式有误，请先核对原始记录")
    return obj


def timestamp(stamp) -> str | None:
    if isinstance(stamp, datetime):
        return stamp.replace(tzinfo=UTC).isoformat()
    return str(stamp) if stamp else None


def books(db: DuckDBClient, owner: str, symbol: str = "") -> list[dict]:
    clause = " AND UPPER(symbol)=?" if symbol else ""
    return db.fetchall_dicts(
        f"""SELECT * FROM (
             SELECT v.*, ROW_NUMBER() OVER (PARTITION BY plan_id ORDER BY revision DESC) AS pos
             FROM user_plan_versions v WHERE user_id=? {clause}
           ) latest WHERE pos=1 AND action<>'archive' ORDER BY recorded_at DESC,plan_id""",
        [owner, symbol] if symbol else [owner],
    )


def pool_levels(row: dict) -> dict:
    return dict(
        low=price(row.get("strike_low")),
        high=price(row.get("strike_high")),
        stop=price(row.get("trailing_stop")) or price(row.get("stop_price")),
        target=price(row.get("tp1_price")) or price(row.get("target_price")),
        planned_pct=row.get("planned_pct"),
    )


def risk_lists(db: DuckDBClient, owner: str, *, lock: bool = False) -> tuple[list, list]:
    suffix = " FOR UPDATE" if lock and hasattr(db, "oltp") else ""
    record = (
        db.fetchone_dict(
            "SELECT slots_json,sop_picks_json FROM user_risk_book WHERE user_id=?" + suffix, [owner]
        )
        or {}
    )
    return decode(record.get("slots_json"), []), decode(record.get("sop_picks_json"), [])


def slot_levels(slot: dict) -> dict:
    return dict(
        low=price(slot.get("trig")),
        high=price(slot.get("trig")),
        stop=price(slot.get("stop")),
        target=price(slot.get("target")),
        planned_pct=value_of(slot.get("planned_pct")),
    )


def collect(db: DuckDBClient, owner: str) -> dict[str, dict]:
    result: dict[str, dict] = {}

    def add(sym: str, source: str, name="", stamp=None, tier="watch", **fields) -> dict:
        row = result.setdefault(
            sym,
            dict(
                symbol=sym,
                name=name or sym,
                tier=tier,
                origin_label=source,
                added_at=timestamp(stamp),
                sources=[],
                **fields,
            ),
        )
        if source not in row["sources"]:
            row["sources"].append(source)
        return row

    for rec in books(db, owner):
        book = _snapshot(rec)
        if book.get("origin"):
            book["origin"]["source"] = label(book["origin"].get("source"))
        for entry in book.get("entries") or []:
            entry["source"] = label(entry.get("source"))
        terms = book["terms"]
        main = terms["scenarios"][terms["primary"]]
        add(
            rec["symbol"].upper(),
            "正式条件单",
            book["name"],
            book.get("terms_at") or book["recorded_at"],
            "formal",
            book=book,
            formal_plan_id="book:" + rec["plan_id"],
            note=terms["goal"],
            **{k: main.get(k) for k in ("low", "high", "stop", "target")},
        )
        for entry in [book.get("origin"), *(book.get("entries") or [])]:
            if entry and entry.get("source"):
                add(rec["symbol"].upper(), entry["source"])
    pool = db.fetchall_dicts(
        """SELECT p.*, m.plan_status, m.planned_pct FROM user_research_pool p
           LEFT JOIN user_battle_plan_meta m ON m.user_id=p.user_id AND UPPER(m.symbol)=UPPER(p.symbol)
           WHERE p.user_id=? AND COALESCE(m.plan_status,'')<>'AI_ARCHIVED'
           AND COALESCE(p.lifecycle_stage,'') NOT IN ('EXITED','ELIMINATED')
           ORDER BY p.added_at DESC,p.pool_id""",
        [owner],
    )
    for p in pool:
        summary = decode(p["ai_summary_json"], {})
        pending = p["plan_status"] == "AI_PENDING"
        sym = p["symbol"].upper()
        row = add(
            sym,
            "AI精选" if pending else label(p["source_tag"]),
            p["name"],
            p["added_at"],
            "ai_pending" if pending else "watch",
            note=summary.get("desk_note", summary.get("why_watch") or p["pattern_label"] or ""),
            **pool_levels(p),
        )
        if isinstance(summary.get("selection"), dict):
            row.setdefault("selection", {**summary["selection"], "analysis_day": summary.get("trade_date")})
        for source in summary.get("desk_sources") or []:
            add(sym, label(source))
    slots, picks = risk_lists(db, owner)
    for slot in slots:
        if isinstance(slot, dict) and (sym := normalize_symbol(slot.get("symbol") or "")):
            add(
                sym,
                "核心计划",
                slot.get("name"),
                slot.get("locked_at"),
                note=slot.get("note") or slot.get("theme") or "",
                **slot_levels(slot),
            )
    for pick in picks:
        if isinstance(pick, str) and (sym := normalize_symbol(pick)):
            add(sym, "复盘观察")["in_sop_picks"] = True
    active = quota_order.active_symbols(db, owner) if result else set()
    for sym, row in result.items():
        row["alerts_mounted"] = sym in active
    return result
