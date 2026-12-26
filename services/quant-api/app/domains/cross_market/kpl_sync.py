"""Publish only the dated portion of curated library details, independently of JX."""

import json
import logging
import re
from datetime import date, datetime, time

from app.connectors.meoz_adapter import MeoZError, MeoZUnauthorizedError
from app.domains.market import sessions
from app.utils.market_symbols import normalize_symbol

from .subtheme_catalog import CATALOG

logger = logging.getLogger(__name__)
THEME_IDS = tuple(dict.fromkeys(i for t in CATALOG for i in t.kpl_theme_ids))


def _members(table):
    for row in table:
        if not isinstance(row, dict):
            continue
        nested = row.get("Level2")
        for level in [row.get("Level1"), *(nested if isinstance(nested, list) else [])]:
            if not isinstance(level, dict) or not isinstance(level.get("Stocks"), list):
                continue
            for stock in level.get("Stocks") or []:
                if not isinstance(stock, dict):
                    continue
                ts = str(stock.get("FirstShelveTime") or "").strip()
                symbol = normalize_symbol(stock.get("StockID"))
                if re.fullmatch(r"[0-9]{6}\.(SH|SZ|BJ)", symbol):
                    yield symbol, int(ts) if re.fullmatch(r"[1-9][0-9]{9}", ts) else None


def sync_subtheme_kpl_members(db, adapter, trade_date, *, stop=None):
    day = date.fromisoformat(str(trade_date))
    today = sessions.now_cn().date()
    if day > today or getattr(db, "read_only", False):
        return 0
    cutoff = datetime.combine(day, time(15), sessions.CN).timestamp()
    batch, refreshed = [], []
    for theme_id in THEME_IDS:
        if stop and stop.is_set():
            break
        try:
            details = adapter.fetch_theme_lib_detail_kp(theme_id=theme_id)
        except MeoZUnauthorizedError:
            break
        except MeoZError:
            logger.warning("Theme detail unavailable for %s", theme_id)
            continue
        if not details or not isinstance(details[0], dict):
            continue
        detail = details[0]
        table = detail.get("table")
        if not isinstance(table, list) or not table:
            continue
        parsed = list(_members(table))
        if not parsed:
            continue
        eligible = {sym for sym, ts in parsed if (day == today if ts is None else ts <= cutoff)}
        code = f"KPLLIB:{theme_id}"
        refreshed.append(code)
        name = str(detail.get("name") or "")[:120]
        for symbol in sorted(eligible):
            batch.append(dict(code=code, symbol=symbol, label=name))
    if refreshed:
        # Replace successful details atomically. Missing responses retain their last good snapshot.
        db.execute(
            """MERGE INTO theme_kpl_members t USING (
                 SELECT unnest(json_transform(value, '{"code":"VARCHAR","symbol":"VARCHAR","label":"VARCHAR"}'))
                 FROM json_each(?)
               ) s ON t.trade_date=? AND t.theme_code=s.code AND t.symbol=s.symbol
               WHEN MATCHED AND t.source='kpl_lib' THEN UPDATE SET theme_name=s.label
               WHEN NOT MATCHED THEN INSERT (trade_date,theme_code,symbol,theme_name,source)
                    VALUES (?,s.code,s.symbol,s.label,'kpl_lib')
               WHEN NOT MATCHED BY SOURCE AND t.trade_date=? AND t.source='kpl_lib'
                    AND list_contains(?::VARCHAR[],t.theme_code) THEN DELETE""",
            [json.dumps(batch, ensure_ascii=False), day, day, day, refreshed],
        )
    return len(batch)
