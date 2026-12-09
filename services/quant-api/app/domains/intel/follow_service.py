"""Multi-target Intelligence Follow & Unread Alert Service (STOCK / SEAT / KOL).

Strict OLTP/OLAP SQL separation:
- OLTP queries: `user_intel_follows`, `stock_kol_reviews`, `intel_raw_items`, `lhb_seat_aliases`.
- OLAP queries: `intel_lhb_seats`, `intel_lhb_summary`, `stock_directory`.
- Merging across stocks, LHB seats, and forum reviews happens in Python memory.
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from app.config import Settings, get_settings
from app.domains.kol.seed_authors import SYSTEM_AGGREGATOR_AUTHORS
from app.domains.review.panoramic.helpers import _load_hotmoney_seat_dict
from app.domains.review.seat_registry import (
    list_seat_aliases,
    normalize_seat_pattern,
    resolve_seat_identity,
)
from app.services.market_data_service import normalize_symbol
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float

CN_TZ = timezone(timedelta(hours=8))
VALID_TARGET_TYPES: frozenset[str] = frozenset({"STOCK", "SEAT", "KOL"})
_DATE_ONLY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_IGNORED_KOL_NAMES: frozenset[str] = SYSTEM_AGGREGATOR_AUTHORS | {
    "东财人气热榜",
    "同花顺人气热榜",
    "系统聚合",
    "人气热榜",
}
_STANCE_LABELS: dict[str, str] = {
    "BULL": "看多",
    "PULLBACK": "低吸",
    "DIVERGE": "分歧",
    "BEAR": "避险",
}


def _now_cn_naive() -> datetime:
    return datetime.now(CN_TZ).replace(tzinfo=None, microsecond=0)


def _fmt_dt(dt: datetime | None) -> str:
    if dt is None:
        return ""
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def _parse_naive_dt(val: Any, *, date_only_time: str = "17:30:00") -> datetime | None:
    if val is None:
        return None
    if isinstance(val, datetime):
        if val.tzinfo is not None:
            return val.astimezone(CN_TZ).replace(tzinfo=None, microsecond=0)
        return val.replace(microsecond=0)
    raw = str(val).strip()
    if not raw:
        return None
    if _DATE_ONLY_RE.match(raw):
        raw = f"{raw} {date_only_time}"
    clean = raw.replace("Z", "+00:00").replace("/", "-")
    try:
        dt = datetime.fromisoformat(clean)
        if dt.tzinfo is not None:
            return dt.astimezone(CN_TZ).replace(tzinfo=None, microsecond=0)
        return dt.replace(microsecond=0)
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(raw[:19], fmt)
        except ValueError:
            continue
    return None


def _normalize_target(
    db: DuckDBClient,
    *,
    target_type: str,
    target_key: str,
    target_name: str,
) -> tuple[str, str, str]:
    ttype = str(target_type or "").strip().upper()
    if ttype not in VALID_TARGET_TYPES:
        raise ValueError("不支持的关注类型，仅支持个股、席位或选手")
    raw_key = str(target_key or "").strip()
    if not raw_key:
        raise ValueError("关注目标标识不能为空")
    clean_name = str(target_name or "").strip()

    if ttype == "STOCK":
        sym = normalize_symbol(raw_key).upper()
        if not clean_name:
            row = db.fetchone_dict(
                "SELECT name FROM stock_directory WHERE UPPER(symbol) = ? LIMIT 1",
                [sym],
            )
            clean_name = str((row or {}).get("name") or sym).strip()
        return ttype, sym[:128], (clean_name or sym)[:128]

    return ttype, raw_key[:128], (clean_name or raw_key)[:128]


def _serialize_follow_row(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "follow_id": str(row.get("follow_id") or ""),
        "user_id": str(row.get("user_id") or ""),
        "target_type": str(row.get("target_type") or "").upper(),
        "target_key": str(row.get("target_key") or ""),
        "target_name": str(row.get("target_name") or ""),
        "note": str(row.get("note") or ""),
        "last_seen_at": _fmt_dt(_parse_naive_dt(row.get("last_seen_at"), date_only_time="00:00:00")),
        "created_at": _fmt_dt(_parse_naive_dt(row.get("created_at"), date_only_time="00:00:00")),
    }


def list_follows(
    db: DuckDBClient,
    *,
    user_id: str,
    target_type: str | None = None,
) -> list[dict[str, Any]]:
    """List user's followed stocks, LHB seats, and KOL authors (pure OLTP)."""
    params: list[Any] = [user_id]
    where = "WHERE user_id = ?"
    if target_type:
        tt = target_type.strip().upper()
        if tt in VALID_TARGET_TYPES:
            where += " AND target_type = ?"
            params.append(tt)
    rows = db.fetchall_dicts(
        f"""
        SELECT follow_id, user_id, target_type, target_key, target_name, note, last_seen_at, created_at
        FROM user_intel_follows
        {where}
        ORDER BY created_at DESC
        """,
        params,
    )
    return [_serialize_follow_row(r) for r in rows]


def _parse_symbols_json(raw: Any) -> list[str]:
    if isinstance(raw, list):
        return [normalize_symbol(str(s)).upper() for s in raw if str(s or "").strip()]
    try:
        parsed = json.loads(str(raw or "[]"))
        if isinstance(parsed, list):
            return [normalize_symbol(str(s)).upper() for s in parsed if str(s or "").strip()]
    except Exception:
        pass
    return []


def _format_wan_net(net_yi: float, buy_yi: float, sell_yi: float, side: str) -> str:
    amt_yi = buy_yi if side == "BUY" and abs(net_yi) < 1e-6 else (net_yi if abs(net_yi) >= 1e-6 else (buy_yi - sell_yi))
    wan = round(amt_yi * 10000.0)
    sign = "+" if wan > 0 else "-" if wan < 0 else ""
    abs_w = abs(wan)
    if abs_w >= 10000:
        return f"{sign}{abs_w / 10000:.2f}亿"
    return f"{sign}{abs_w}万"


def _collect_events_for_follows(
    db: DuckDBClient,
    follows: list[dict[str, Any]],
    *,
    days: int,
    settings: Settings | None = None,
) -> list[dict[str, Any]]:
    """Aggregate matching events across KOL reviews (OLTP), catalyst news (OLTP), and LHB seats (OLAP)."""
    if not follows:
        return []

    cutoff_date = (_now_cn_naive() - timedelta(days=max(1, min(30, days)) - 1)).strftime("%Y-%m-%d")
    stock_follows = [f for f in follows if f["target_type"] == "STOCK"]
    seat_follows = [f for f in follows if f["target_type"] == "SEAT"]
    kol_follows = [f for f in follows if f["target_type"] == "KOL"]

    stock_by_sym: dict[str, dict[str, Any]] = {
        normalize_symbol(f["target_key"]).upper(): f for f in stock_follows
    }
    raw_events: list[dict[str, Any]] = []

    # 1. Pure OLTP: KOL & human stock reviews (`stock_kol_reviews`)
    if stock_follows or kol_follows:
        kol_rows = db.fetchall_dicts(
            """
            SELECT review_id, CAST(trade_date AS VARCHAR) AS trade_date, UPPER(symbol) AS symbol,
                   stock_name, author_id, author_name, author_tier, source_platform, source_url,
                   published_at, stance, summary_text, key_levels_text
            FROM stock_kol_reviews
            WHERE is_ai_simulated = FALSE AND CAST(trade_date AS VARCHAR) >= ?
            ORDER BY published_at DESC, created_at DESC
            LIMIT 400
            """,
            [cutoff_date],
        )
        for r in kol_rows:
            author_name = str(r.get("author_name") or "").strip()
            if not author_name or author_name in _IGNORED_KOL_NAMES:
                continue
            author_id = str(r.get("author_id") or "").strip()
            sym = normalize_symbol(str(r.get("symbol") or "")).upper()
            stock_name = str(r.get("stock_name") or sym).strip()
            stance_code = str(r.get("stance") or "DIVERGE").upper()
            stance_cn = _STANCE_LABELS.get(stance_code, "观点")
            ev_dt = _parse_naive_dt(r.get("published_at") or r.get("trade_date"), date_only_time="15:00:00")
            ev_time = _fmt_dt(ev_dt)
            review_id = str(r.get("review_id") or "")
            summary = str(r.get("summary_text") or "").strip()
            levels = str(r.get("key_levels_text") or "").strip()
            full_summary = f"{summary}（关键位：{levels}）" if levels and levels not in summary else summary
            source = str(r.get("source_platform") or "公开实盘").strip()
            source_url = str(r.get("source_url") or "").strip()

            for kf in kol_follows:
                if (author_id and author_id == kf["target_key"]) or author_name in (
                    kf["target_key"],
                    kf["target_name"],
                ):
                    raw_events.append(
                        {
                            "event_id": f"kol:{review_id}",
                            "event_kind": "KOL_REVIEW",
                            "follow_id": kf["follow_id"],
                            "target_type": "KOL",
                            "target_key": kf["target_key"],
                            "target_name": kf["target_name"],
                            "symbol": sym,
                            "stock_name": stock_name,
                            "title": f"{author_name} · {stance_cn}「{stock_name}」",
                            "summary": full_summary or f"{author_name}在{source}点评了{stock_name}",
                            "source": source,
                            "source_url": source_url,
                            "stance": stance_code,
                            "event_time": ev_time,
                            "_ev_dt": ev_dt,
                            "_seen_dt": _parse_naive_dt(kf.get("last_seen_at"), date_only_time="00:00:00"),
                        }
                    )

            sf = stock_by_sym.get(sym)
            if sf is not None:
                raw_events.append(
                    {
                        "event_id": f"kol:{review_id}",
                        "event_kind": "KOL_REVIEW",
                        "follow_id": sf["follow_id"],
                        "target_type": "STOCK",
                        "target_key": sf["target_key"],
                        "target_name": sf["target_name"],
                        "symbol": sym,
                        "stock_name": stock_name,
                        "title": f"{stock_name}获「{author_name}」{stance_cn}点评",
                        "summary": full_summary or f"{source}实盘观点更新",
                        "source": source,
                        "source_url": source_url,
                        "stance": stance_code,
                        "event_time": ev_time,
                        "_ev_dt": ev_dt,
                        "_seen_dt": _parse_naive_dt(sf.get("last_seen_at"), date_only_time="00:00:00"),
                    }
                )

    # 2. Pure OLTP: Catalyst flashes / announcements / reports (`intel_raw_items`)
    if stock_follows:
        news_rows = db.fetchall_dicts(
            """
            SELECT item_id, CAST(trade_date AS VARCHAR) AS trade_date, source_name, category,
                   title, summary, url, published_at, symbols_json
            FROM intel_raw_items
            WHERE CAST(trade_date AS VARCHAR) >= ?
            ORDER BY published_at DESC, created_at DESC
            LIMIT 250
            """,
            [cutoff_date],
        )
        for n in news_rows:
            syms = _parse_symbols_json(n.get("symbols_json"))
            if not syms:
                continue
            item_id = str(n.get("item_id") or "")
            title = str(n.get("title") or "").strip()
            summary = str(n.get("summary") or title).strip()
            source = str(n.get("source_name") or "市场快讯").strip()
            url = str(n.get("url") or "").strip()
            ev_dt = _parse_naive_dt(n.get("published_at") or n.get("trade_date"), date_only_time="15:00:00")
            ev_time = _fmt_dt(ev_dt)
            for sym in syms:
                sf = stock_by_sym.get(sym)
                if sf is None:
                    continue
                raw_events.append(
                    {
                        "event_id": f"news:{item_id}",
                        "event_kind": "CATALYST_NEWS",
                        "follow_id": sf["follow_id"],
                        "target_type": "STOCK",
                        "target_key": sf["target_key"],
                        "target_name": sf["target_name"],
                        "symbol": sym,
                        "stock_name": sf["target_name"],
                        "title": title,
                        "summary": summary,
                        "source": source,
                        "source_url": url,
                        "stance": "",
                        "event_time": ev_time,
                        "_ev_dt": ev_dt,
                        "_seen_dt": _parse_naive_dt(sf.get("last_seen_at"), date_only_time="00:00:00"),
                    }
                )

    # 3. Pure OLAP (`intel_lhb_seats` LEFT JOIN `intel_lhb_summary` LEFT JOIN `stock_directory`)
    #    Resolved in Python using OLTP `lhb_seat_aliases` — NEVER joined across DB layers.
    if stock_follows or seat_follows:
        alias_rows = list_seat_aliases(db, active_only=True)
        cfg = settings or get_settings()
        hm_entries = _load_hotmoney_seat_dict(cfg)
        seat_rows = db.fetchall_dicts(
            """
            SELECT CAST(s.trade_date AS VARCHAR) AS trade_date,
                   UPPER(s.symbol) AS symbol,
                   s.side,
                   s.seat_idx,
                   s.seat_name,
                   s.hot_money_tag,
                   s.buy_yi,
                   s.sell_yi,
                   s.net_yi,
                   COALESCE(m.name, d.name, s.symbol) AS stock_name
            FROM intel_lhb_seats s
            LEFT JOIN intel_lhb_summary m
              ON s.trade_date = m.trade_date AND UPPER(s.symbol) = UPPER(m.symbol)
            LEFT JOIN stock_directory d
              ON UPPER(s.symbol) = UPPER(d.symbol)
            WHERE CAST(s.trade_date AS VARCHAR) >= ?
            ORDER BY s.trade_date DESC, ABS(s.net_yi) DESC
            LIMIT 600
            """,
            [cutoff_date],
        )

        seat_norms = [
            (f, {f["target_key"], f["target_name"]}, normalize_seat_pattern(f["target_key"]))
            for f in seat_follows
        ]

        for row in seat_rows:
            td = str(row.get("trade_date") or "")[:10]
            if not td:
                continue
            sym = normalize_symbol(str(row.get("symbol") or "")).upper()
            stock_name = str(row.get("stock_name") or sym).strip()
            side = str(row.get("side") or "BUY").upper()
            seat_idx = int(row.get("seat_idx") or 0)
            seat_name = str(row.get("seat_name") or "").strip()
            hm_tag = str(row.get("hot_money_tag") or "").strip()
            raw_buy = safe_float(row.get("buy_yi"), 0.0)
            raw_sell = safe_float(row.get("sell_yi"), 0.0)
            raw_net = safe_float(row.get("net_yi"), 0.0)
            buy_yi = raw_buy / 1e8 if abs(raw_buy) > 500.0 else raw_buy
            sell_yi = raw_sell / 1e8 if abs(raw_sell) > 500.0 else raw_sell
            net_yi = raw_buy / 1e8 - raw_sell / 1e8 if abs(raw_net) > 500.0 else raw_net

            _, resolved_label, _, _ = resolve_seat_identity(
                seat_name, alias_rows=alias_rows, hm_entries=hm_entries
            )
            trader_display = resolved_label or hm_tag or seat_name
            norm_seat = normalize_seat_pattern(seat_name)
            net_label = _format_wan_net(net_yi, buy_yi, sell_yi, side)
            side_cn = "买入" if side == "BUY" else "卖出"
            ev_dt = _parse_naive_dt(td, date_only_time="17:30:00")
            ev_time = _fmt_dt(ev_dt)
            ev_id = f"lhb:{td}:{sym}:{side}:{seat_idx}"

            for f_obj, label_set, f_norm in seat_norms:
                matched = (
                    (resolved_label and resolved_label in label_set)
                    or (hm_tag and hm_tag in label_set)
                    or (f_obj["target_key"] in seat_name)
                    or (f_norm and norm_seat and (f_norm == norm_seat or f_norm in norm_seat))
                )
                if not matched:
                    continue
                raw_events.append(
                    {
                        "event_id": ev_id,
                        "event_kind": "LHB_SEAT",
                        "follow_id": f_obj["follow_id"],
                        "target_type": "SEAT",
                        "target_key": f_obj["target_key"],
                        "target_name": f_obj["target_name"],
                        "symbol": sym,
                        "stock_name": stock_name,
                        "title": f"{f_obj['target_name']} 龙虎榜{side_cn}「{stock_name}」",
                        "summary": f"{td} {seat_name}（{trader_display}）净额 {net_label}",
                        "source": "龙虎榜席位",
                        "source_url": "",
                        "stance": side,
                        "event_time": ev_time,
                        "_ev_dt": ev_dt,
                        "_seen_dt": _parse_naive_dt(f_obj.get("last_seen_at"), date_only_time="00:00:00"),
                    }
                )

            sf = stock_by_sym.get(sym)
            if sf is not None:
                raw_events.append(
                    {
                        "event_id": ev_id,
                        "event_kind": "LHB_SEAT",
                        "follow_id": sf["follow_id"],
                        "target_type": "STOCK",
                        "target_key": sf["target_key"],
                        "target_name": sf["target_name"],
                        "symbol": sym,
                        "stock_name": stock_name,
                        "title": f"{stock_name} 龙虎榜现身「{trader_display}」",
                        "summary": f"{td} {side_cn}席位：{seat_name}，净额 {net_label}",
                        "source": "龙虎榜席位",
                        "source_url": "",
                        "stance": side,
                        "event_time": ev_time,
                        "_ev_dt": ev_dt,
                        "_seen_dt": _parse_naive_dt(sf.get("last_seen_at"), date_only_time="00:00:00"),
                    }
                )

    deduped: list[dict[str, Any]] = []
    seen_pairs: set[tuple[str, str]] = set()
    for ev in raw_events:
        pair = (ev["follow_id"], ev["event_id"])
        if pair in seen_pairs:
            continue
        seen_pairs.add(pair)
        ev_dt = ev.pop("_ev_dt", None)
        seen_dt = ev.pop("_seen_dt", None)
        ev["is_unread"] = bool(ev_dt is not None and (seen_dt is None or ev_dt > seen_dt))
        deduped.append(ev)

    deduped.sort(key=lambda x: x.get("event_time") or "", reverse=True)
    return deduped


def upsert_follow(
    db: DuckDBClient,
    *,
    user_id: str,
    target_type: str,
    target_key: str,
    target_name: str = "",
    note: str = "",
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Create or update a user's intel follow target (STOCK | SEAT | KOL)."""
    ttype, clean_key, clean_name = _normalize_target(
        db,
        target_type=target_type,
        target_key=target_key,
        target_name=target_name,
    )
    clean_note = str(note or "").strip()[:240]
    existing = db.fetchone_dict(
        """
        SELECT follow_id, user_id, target_type, target_key, target_name, note, last_seen_at, created_at
        FROM user_intel_follows
        WHERE user_id = ? AND target_type = ? AND target_key = ?
        LIMIT 1
        """,
        [user_id, ttype, clean_key],
    )
    if existing:
        if clean_name != existing.get("target_name") or (clean_note and clean_note != existing.get("note")):
            db.execute(
                "UPDATE user_intel_follows SET target_name = ?, note = ? WHERE follow_id = ? AND user_id = ?",
                [clean_name, clean_note or str(existing.get("note") or ""), existing["follow_id"], user_id],
            )
            existing["target_name"] = clean_name
            if clean_note:
                existing["note"] = clean_note
        res = _serialize_follow_row(existing)
        res["created"] = False
        return res

    fid = str(uuid.uuid4())
    now = _now_cn_naive()
    probe = {
        "follow_id": fid,
        "user_id": user_id,
        "target_type": ttype,
        "target_key": clean_key,
        "target_name": clean_name,
        "note": clean_note,
        "last_seen_at": _fmt_dt(now),
        "created_at": _fmt_dt(now),
    }
    # Align initial watermark with any already-present event timestamp (e.g. today's 17:30 LHB)
    # so existing items don't fire a false alert immediately upon clicking Follow.
    existing_evs = _collect_events_for_follows(db, [probe], days=3, settings=settings)
    seen_dt = now
    for ev in existing_evs:
        dt = _parse_naive_dt(ev.get("event_time"))
        if dt is not None and dt > seen_dt:
            seen_dt = dt

    db.execute(
        """
        INSERT INTO user_intel_follows (
            follow_id, user_id, target_type, target_key, target_name, note, last_seen_at, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [fid, user_id, ttype, clean_key, clean_name, clean_note, seen_dt, now],
    )
    return {
        "follow_id": fid,
        "user_id": user_id,
        "target_type": ttype,
        "target_key": clean_key,
        "target_name": clean_name,
        "note": clean_note,
        "last_seen_at": _fmt_dt(seen_dt),
        "created_at": _fmt_dt(now),
        "created": True,
    }


def delete_follow(db: DuckDBClient, *, user_id: str, follow_id: str) -> bool:
    """Remove a follow record owned by `user_id`."""
    row = db.fetchone_dict(
        "SELECT follow_id FROM user_intel_follows WHERE follow_id = ? AND user_id = ? LIMIT 1",
        [follow_id, user_id],
    )
    if not row:
        return False
    db.execute(
        "DELETE FROM user_intel_follows WHERE follow_id = ? AND user_id = ?",
        [follow_id, user_id],
    )
    return True


def get_follows_feed(
    db: DuckDBClient,
    *,
    user_id: str,
    days: int = 7,
    limit: int = 60,
    target_type: str | None = None,
    unread_only: bool = False,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Return user's follows, aggregated real-time dynamic feed, and unread counters."""
    follows = list_follows(db, user_id=user_id, target_type=target_type)
    if not follows:
        return {"follows": [], "events": [], "unread_count": 0, "unread_by_follow": {}}

    events = _collect_events_for_follows(db, follows, days=days, settings=settings)
    unread_by_follow: dict[str, int] = {}
    for ev in events:
        if ev.get("is_unread"):
            fid = str(ev["follow_id"])
            unread_by_follow[fid] = unread_by_follow.get(fid, 0) + 1

    for f in follows:
        f["unread_count"] = unread_by_follow.get(f["follow_id"], 0)

    filtered_events = [ev for ev in events if ev.get("is_unread")] if unread_only else events
    safe_limit = max(1, min(150, limit))
    return {
        "follows": follows,
        "events": filtered_events[:safe_limit],
        "unread_count": sum(unread_by_follow.values()),
        "unread_by_follow": unread_by_follow,
    }


def mark_follows_read(
    db: DuckDBClient,
    *,
    user_id: str,
    follow_id: str | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Advance `last_seen_at` to clear unread events for one follow or all user follows."""
    follows = list_follows(db, user_id=user_id)
    targets = [f for f in follows if not follow_id or f["follow_id"] == follow_id]
    if follow_id and not targets:
        return {"updated": False, "follow_id": follow_id, "last_seen_at": ""}

    seen_ts = _now_cn_naive()
    if targets:
        current_events = _collect_events_for_follows(db, targets, days=7, settings=settings)
        for ev in current_events:
            dt = _parse_naive_dt(ev.get("event_time"))
            if dt is not None and dt > seen_ts:
                seen_ts = dt

    if follow_id:
        db.execute(
            "UPDATE user_intel_follows SET last_seen_at = ? WHERE user_id = ? AND follow_id = ?",
            [seen_ts, user_id, follow_id],
        )
    else:
        db.execute(
            "UPDATE user_intel_follows SET last_seen_at = ? WHERE user_id = ?",
            [seen_ts, user_id],
        )

    return {
        "updated": True,
        "follow_id": follow_id,
        "last_seen_at": _fmt_dt(seen_ts),
    }
