"""Broadcast the first qualifying observation and one resonance upgrade per symbol and day."""

import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from typing import Any
from uuid import uuid4

from fastapi import HTTPException

from app.auth.security import AuthUser
from app.domains.admin.settings_store import barrage_enabled, barrage_strategy_signals_enabled
from app.domains.audit.logger import write_audit_log
from app.domains.barrage.mentions import _CN, _percentage, hydrate_pct_chg
from app.domains.barrage.moderation import clean_text
from app.domains.barrage.schemas import BarrageMention, BarrageMessageItem
from app.domains.barrage.service import timestamp, utc_now
from app.domains.strategy.intraday_timeline import is_confirmed_signal
from app.domains.strategy.intraday_timeline_store import Row, load_timeline_rows_db, merge_timeline_rows
from app.domains.strategy.repository import list_strategy_versions
from app.engines.strategy_arena import AUCTION_STRATEGY_IDS, STRATEGY_BY_ID, is_retired_strategy
from app.infra.redis_client import RedisRuntime
from app.infra.redis_keys import BARRAGE_EVENTS_CHANNEL
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float

STRATEGY_SIGNAL_USER_ID = "__system_strategy__"
MAX_PER_STRATEGY_PER_TICK = 2
MAX_SIGNALS_PER_TICK = 5
TEST_SIGNAL_COOLDOWN_SEC = 5
_GRADE_RANK = {"S": 2, "A": 1}
_INVALID_NAME = re.compile(r"DNA|scumbag|DuckDB|Redis|API|JSON|MeoZ|VWAP|VBP|SOP|NaN|undefined|Infinity", re.I)
_INSERT = """
    INSERT INTO barrage_messages
        (message_id, channel, user_id, author_name, is_anonymous, content, stance,
         symbol, symbol_name, symbol_market, mentions_json, created_at)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ON CONFLICT (message_id) DO NOTHING
    RETURNING message_id
"""


def _eligible_strategy(sid: str) -> bool:
    return sid in STRATEGY_BY_ID and not is_retired_strategy(sid) and not STRATEGY_BY_ID[sid].get("is_observation_demoted")


def _is_tail_blocked_row(row: Row) -> bool:
    reason, tag = str(row.get("first_reason") or ""), str(row.get("first_signal_tag") or "")
    return reason.startswith("尾段砸盘") or "尾段砸盘" in tag


def _eligible_hit(sid: str, hit: Row) -> bool:
    factors = hit.get("factors") or {}
    return (
        _eligible_strategy(sid)
        and str(hit.get("grade")).upper() in _GRADE_RANK
        and bool(re.fullmatch(_CN, str(hit.get("symbol") or "").upper()))
        and isinstance(factors, dict)
        and not factors.get("tail_hard_block")
    )


def _tag(hit: Row) -> str:
    factors = hit.get("factors") or {}
    tags = (factors.get("dna_tag"), hit.get("signal_tag"), factors.get("signal_tag"), hit.get("first_signal_tag"))
    for value in tags:
        tag = clean_text(value) if isinstance(value, str) else ""
        if _INVALID_NAME.search(tag):
            continue
        if re.search(r"[\u4e00-\u9fff]", tag) and re.fullmatch(r"[\u4e00-\u9fff0-9 ·，。％、（）()＋+%./：:-]+", tag):
            return tag
    return "盘中首次触发"


def _rank(hit: Row) -> tuple[int, float]:
    return _GRADE_RANK[hit["grade"].upper()], safe_float(hit.get("score"))


@dataclass
class _Candidate:
    symbol: str
    all_sids: list[str]
    fresh_sids: list[str]
    hit: Row

    def priority(self) -> tuple[int, int, float, int, str]:
        grade, score = _rank(self.hit)
        is_res = len(self.all_sids) >= 2
        return -int(is_res), -grade, -score, -len(self.all_sids), self.symbol

    def text(self, *, preview: bool) -> tuple[str, str]:
        names = [STRATEGY_BY_ID[sid]["short_name"] for sid in self.all_sids[:2]]
        grade = self.hit["grade"].upper()
        rating = f"{grade}级 {safe_float(self.hit.get('score')):.0f}分"
        tag = _tag(self.hit)
        count = len(self.all_sids)
        if count == 1:
            prefix = "实盘示例 · " if preview else ""
            return names[0], f"{prefix}{rating} · {tag}"[:60]
        prefix = "双策略共振" if count == 2 else f"{count}策略共振"
        labels = "+".join(names) + (f"等{count}策略" if count > 2 else "")
        base = f"{prefix}（{labels}）· {rating}"
        full = f"{base} · {tag}"
        return "多策略共振", full if len(full) <= 60 else base[:60]


def _select(
    trade_date: str, prev_rows: list[Row], next_rows: list[Row],
    picks_by_sid: dict[str, list[Row]], bars_map: dict[str, Row],
) -> list[_Candidate]:
    previous_confirmed = set()
    prior: dict[str, set[str]] = defaultdict(set)
    for row in prev_rows:
        if row.get("trade_date") != trade_date or not is_confirmed_signal(row):
            continue
        sid, sym = row["strategy_id"], row["symbol"]
        previous_confirmed.add((sid, sym))
        grade = str(row.get("first_grade")).upper()
        if _eligible_strategy(sid) and grade in _GRADE_RANK and not _is_tail_blocked_row(row):
            prior[sym].add(sid)

    lookup = {
        (sid, str(h["symbol"]).upper()): h
        for sid, picks in picks_by_sid.items() for h in picks if h.get("symbol")
    }
    fresh: dict[str, dict[str, Row]] = defaultdict(dict)
    for row in next_rows:
        if row.get("trade_date") != trade_date or not is_confirmed_signal(row):
            continue
        sid, sym = row["strategy_id"], row["symbol"]
        hit = lookup.get((sid, sym))
        if (sid, sym) in previous_confirmed or not hit or not _eligible_hit(sid, hit):
            continue
        bar = bars_map.get(sym) or {}
        if bar.get("trade_date", trade_date) != trade_date or bar.get("symbol", sym) != sym:
            continue
        if safe_float(bar.get("close")) <= 0 and not (
            sid in AUCTION_STRATEGY_IDS and safe_float(bar.get("open")) > 0
        ):
            continue
        fresh[sym][sid] = {**hit, "name": hit.get("name") or row.get("name") or bar.get("name")}

    candidates = [
        _Candidate(sym, [*sorted(prior[sym]), *hits], list(hits), max(hits.values(), key=_rank))
        for sym, hits in fresh.items()
    ]
    return sorted(candidates, key=_Candidate.priority)


def _insert(
    tx: DuckDBClient, candidate: _Candidate, mid: str, *, preview: bool = False
) -> BarrageMessageItem | None:
    author, content = candidate.text(preview=preview)
    sym = candidate.symbol
    name = clean_text(str(candidate.hit.get("name") or ""))[:64] or sym
    if _INVALID_NAME.search(name):
        name = sym
    mention = BarrageMention(symbol=sym, name=name, market="CN_A")
    now = utc_now()
    params = [
        mid, "CN_A", STRATEGY_SIGNAL_USER_ID, author, False, content, "SIGNAL", sym, name, "CN_A",
        f"[{mention.model_dump_json(exclude_none=True)}]", now,
    ]
    if not tx.execute_returning_one(_INSERT, params):
        return None
    return BarrageMessageItem(
        message_id=mid, channel="CN_A", author_label=author, is_anonymous=False, is_self=False,
        content=content, stance="SIGNAL", is_resonance=len(candidate.all_sids) >= 2,
        symbol=sym, symbol_name=name, symbol_market="CN_A", mentions=[mention],
        like_count=0, liked_by_me=False, created_at=timestamp(now),
    )


def _publish(rt: RedisRuntime, item: BarrageMessageItem) -> None:
    event = {"type": "barrage_new", "channel": item.channel, "item": item.model_dump(exclude={"is_self"})}
    rt.publish_event({**event, "_sender_uid": STRATEGY_SIGNAL_USER_ID}, channel=BARRAGE_EVENTS_CHANNEL)


def _signal_id(trade_date: str, symbol: str, kind: str) -> str:
    if kind == "latent_confirm":
        kind = "first"
    digest = sha256(f"{trade_date}|{symbol}|{kind}".encode()).hexdigest()[:24]
    if kind in ("first", "upgrade"):
        prefix = "r" if kind == "upgrade" else "i"
        return f"sig_{prefix}_{digest[:22]}"
    return f"sig_{kind.lower()}_{digest}"


def publish_intraday_strategy_signals(
    db: DuckDBClient, rt: RedisRuntime, *, trade_date: str, prev_rows: list[Row], next_rows: list[Row],
    picks_by_sid: dict[str, list[Row]], bars_map: dict[str, Row],
    persisted_prev_rows: list[Row] | None = None,
) -> dict[str, Any]:
    if not barrage_enabled(db) or not barrage_strategy_signals_enabled(db):
        return {"published": 0, "reason": "disabled"}
    if persisted_prev_rows is None:
        persisted_prev_rows = load_timeline_rows_db(db, trade_date)
    previous = merge_timeline_rows(trade_date, prev_rows, persisted_prev_rows)
    published = 0
    strategy_published: Counter[str] = Counter()
    for candidate in _select(trade_date, previous, next_rows, picks_by_sid, bars_map):
        if published >= MAX_SIGNALS_PER_TICK:
            break
        if not any(strategy_published[sid] < MAX_PER_STRATEGY_PER_TICK for sid in candidate.fresh_sids):
            continue
        kind = "R" if len(candidate.all_sids) >= 2 else "S"
        with db.oltp_transaction() as tx:
            if kind == "S" and tx.fetch_scalar(
                "SELECT 1 FROM barrage_messages WHERE message_id = ?", [_signal_id(trade_date, candidate.symbol, "R")]
            ):
                continue
            item = _insert(tx, candidate, _signal_id(trade_date, candidate.symbol, kind))
        if item is None:
            continue
        published += 1
        strategy_published.update(candidate.fresh_sids)
        item.mentions[0].pct_chg = _percentage(bars_map[candidate.symbol].get("pct_chg"))
        _publish(rt, item)
    return {"published": published}


def _sample(db: DuckDBClient) -> _Candidate:
    versions = list_strategy_versions(db, status_filter="ACTIVE")
    vids = {v["version_id"]: v["strategy_id"] for v in versions if _eligible_strategy(v["strategy_id"])}
    if vids:
        slots = ",".join("?" for _ in vids)
        daily = db.fetchall_dicts(
            f"""SELECT trade_date, version_id, strategy_id, symbol, name, grade, score, factors_json
                FROM strategy_daily_picks WHERE version_id IN ({slots}) AND grade IN ('S', 'A')
                ORDER BY trade_date DESC, score DESC LIMIT 20""", list(vids),
        )
        for pick in daily:
            sid = vids[pick["version_id"]]
            raw = pick["factors_json"]
            try:
                pick["factors"] = json.loads(raw) if isinstance(raw, str) else raw
            except ValueError:
                continue
            if sid == pick["strategy_id"] and _eligible_hit(sid, pick):
                return _Candidate(pick["symbol"], [sid], [], pick)

        sids = sorted(set(vids.values()))
        slots = ",".join("?" for _ in sids)
        intraday = db.fetchall_dicts(
            f"""SELECT trade_date, strategy_id, symbol, name, first_grade AS grade, first_score AS score,
                       first_signal_tag, first_reason FROM strategy_intraday_signals
                WHERE strategy_id IN ({slots}) AND first_grade IN ('S', 'A')
                ORDER BY trade_date DESC, first_seen_at DESC, first_score DESC LIMIT 20""", sids,
        )
        for pick in intraday:
            sid = pick["strategy_id"]
            if _eligible_hit(sid, pick) and not _is_tail_blocked_row(pick):
                return _Candidate(pick["symbol"], [sid], [], pick)
    raise HTTPException(404, "暂无可用实盘策略出股样本")


def publish_admin_test_strategy_signal(
    db: DuckDBClient, rt: RedisRuntime, actor: AuthUser
) -> BarrageMessageItem:
    if not barrage_enabled(db):
        raise HTTPException(403, "全站弹幕当前已暂停")
    if not barrage_strategy_signals_enabled(db):
        raise HTTPException(403, "策略出股弹幕当前已暂停，请先开启后再试播")
    candidate = _sample(db)
    throttle_key = f"pgc:barrage:test_sig:{actor.user_id}"
    if not rt.acquire_throttle_slot(throttle_key, ttl_seconds=TEST_SIGNAL_COOLDOWN_SEC):
        raise HTTPException(429, "操作过于频繁，请 5 秒后再试")
    with db.oltp_transaction() as tx:
        item = _insert(tx, candidate, "sig_t_" + uuid4().hex[:24], preview=True)
        if not item:
            raise HTTPException(409, "示例弹幕已发送")
        write_audit_log(
            tx, category="admin_action", action="barrage_test_signal", actor_user_id=actor.user_id,
            actor_username=actor.username, resource_type="barrage", resource_id=item.message_id,
            detail={
                "strategy_id": candidate.all_sids[0], "symbol": item.symbol,
                "trade_date": str(candidate.hit["trade_date"]),
            },
            required=True,
        )
    hydrate_pct_chg(db, rt, item.mentions)
    _publish(rt, item)
    return item


def publish_ignition_signal(
    db: DuckDBClient, rt: RedisRuntime, day: str, code: str, phase: str, text: str,
    *, at: datetime | None = None, after_commit: list | None = None,
) -> bool:
    """System sector announcements have no stock mention and no member identity."""
    if not barrage_enabled(db) or not barrage_strategy_signals_enabled(db):
        return False
    text = clean_text(text)[:60]
    if not text or _INVALID_NAME.search(text):
        return False
    now = at.astimezone(UTC).replace(tzinfo=None) if at else utc_now()
    mid, author = _signal_id(day, code, phase), "板块异动"
    if not db.execute_returning_one(_INSERT, [
        mid, "CN_A", STRATEGY_SIGNAL_USER_ID, author, False, text, "SIGNAL", "", "", "", "[]", now,
    ]):
        return False
    item = BarrageMessageItem(
        message_id=mid, channel="CN_A", author_label=author, is_anonymous=False, is_self=False,
        content=text, stance="SIGNAL", is_resonance=phase=="upgrade", symbol="", symbol_name="",
        symbol_market="", mentions=[], like_count=0, liked_by_me=False, created_at=timestamp(now),
    )
    if after_commit is not None:
        after_commit.append(lambda: _publish(rt, item))
    else:
        _publish(rt, item)
    return True
