"""US Elite Options Universe Seed & CRUD Domain Service (ADR-002 Decision 2)."""

from __future__ import annotations

import re
from typing import Any

from fastapi import HTTPException

from app.storage.duckdb_client import DuckDBClient

_US_SYMBOL_RE = re.compile(r"^[A-Z0-9.:-]{1,32}$")
_VALID_ASSET_CLASSES = frozenset({"EQUITY", "ETF"})

# 25 high-liquidity US options underlyings (Index ETFs, Mag7/Tech, High-Vol & China ADRs)
DEFAULT_US_ELITE_POOL: tuple[tuple[str, str, str, str, bool, int], ...] = (
    ("SPY", "标普500指数ETF", "指数ETF", "ETF", True, 1),
    ("QQQ", "纳指100指数ETF", "指数ETF", "ETF", True, 2),
    ("IWM", "罗素2000小盘ETF", "指数ETF", "ETF", True, 3),
    ("TLT", "20年美债ETF", "宏观利率", "ETF", True, 4),
    ("GLD", "黄金现货ETF", "大宗商品", "ETF", True, 5),
    ("NVDA", "英伟达", "算力芯片", "EQUITY", True, 10),
    ("AAPL", "苹果", "消费电子", "EQUITY", True, 11),
    ("MSFT", "微软", "云计算与AI", "EQUITY", True, 12),
    ("AMZN", "亚马逊", "电商与云服务", "EQUITY", True, 13),
    ("META", "Meta", "社交与广告", "EQUITY", True, 14),
    ("GOOGL", "谷歌", "搜索与AI", "EQUITY", True, 15),
    ("TSLA", "特斯拉", "新能源与智驾", "EQUITY", True, 16),
    ("AMD", "超威半导体", "算力芯片", "EQUITY", True, 17),
    ("AVGO", "博通", "网络与AI芯片", "EQUITY", True, 18),
    ("NFLX", "奈飞", "流媒体", "EQUITY", True, 19),
    ("PLTR", "Palantir", "企业AI软件", "EQUITY", True, 20),
    ("SMCI", "超微电脑", "AI服务器", "EQUITY", True, 21),
    ("ARM", "Arm控股", "芯片架构", "EQUITY", True, 22),
    ("MU", "美光科技", "存储芯片", "EQUITY", True, 23),
    ("COIN", "Coinbase", "数字资产", "EQUITY", True, 30),
    ("MSTR", "MicroStrategy", "数字资产", "EQUITY", True, 31),
    ("HOOD", "Robinhood", "互联网券商", "EQUITY", True, 32),
    ("BABA", "阿里巴巴", "中概互联", "EQUITY", True, 40),
    ("PDD", "拼多多", "中概电商", "EQUITY", True, 41),
    ("BILI", "哔哩哔哩", "中概文娱", "EQUITY", True, 42),
)


def normalize_us_symbol(raw: str) -> str:
    """Normalize a US ticker or OCC option symbol without appending CN_A suffixes."""
    clean = str(raw or "").strip().upper()
    if not clean or not _US_SYMBOL_RE.match(clean):
        raise ValueError(f"无效的美股标的或合约代码: {raw!r}")
    return clean


def _normalize_underlying_for_pool(raw: str) -> str:
    sym = normalize_us_symbol(raw)
    if sym.startswith("O:") or len(sym) > 16:
        raise ValueError(f"精锐池仅支持美股正股/ETF 标的，不支持期权合约码: {raw!r}")
    return sym


def ensure_us_universe_seeded(db: DuckDBClient) -> int:
    """Idempotently seed the 25-symbol US elite pool if `us_universe_symbols` is empty."""
    cnt = int(db.fetch_scalar("SELECT COUNT(*) FROM us_universe_symbols") or 0)
    if cnt > 0:
        return 0
    db.executemany(
        "INSERT OR IGNORE INTO us_universe_symbols "
        "(symbol, name_cn, sector, asset_class, enabled, sort_order) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        DEFAULT_US_ELITE_POOL,
    )
    return len(DEFAULT_US_ELITE_POOL)


def list_us_universe(db: DuckDBClient, *, enabled_only: bool = True) -> list[dict[str, Any]]:
    """List US elite pool symbols ordered by `sort_order ASC, symbol ASC`."""
    ensure_us_universe_seeded(db)
    sql = (
        "SELECT symbol, name_cn, sector, asset_class, enabled, sort_order, updated_at "
        "FROM us_universe_symbols "
    )
    if enabled_only:
        sql += "WHERE enabled = TRUE "
    sql += "ORDER BY sort_order ASC, symbol ASC"
    return db.fetchall_dicts(sql)


def upsert_us_universe_symbol(
    db: DuckDBClient,
    *,
    symbol: str,
    name_cn: str,
    sector: str = "",
    asset_class: str = "EQUITY",
    enabled: bool = True,
    sort_order: int = 100,
) -> dict[str, Any]:
    """Create or replace an underlying symbol in `us_universe_symbols`."""
    try:
        sym = _normalize_underlying_for_pool(symbol)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    clean_name = str(name_cn or "").strip()
    if not clean_name:
        raise HTTPException(status_code=400, detail="标的中文名称不能为空")

    clean_ac = str(asset_class or "EQUITY").strip().upper()
    if clean_ac not in _VALID_ASSET_CLASSES:
        raise HTTPException(status_code=400, detail=f"不支持的资产类别: {asset_class}")

    clean_sector = str(sector or "").strip()[:64]
    db.execute(
        "INSERT OR REPLACE INTO us_universe_symbols "
        "(symbol, name_cn, sector, asset_class, enabled, sort_order, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)",
        [sym, clean_name[:64], clean_sector, clean_ac, bool(enabled), int(sort_order)],
    )
    row = db.fetchone_dict(
        "SELECT symbol, name_cn, sector, asset_class, enabled, sort_order, updated_at "
        "FROM us_universe_symbols WHERE symbol = ?",
        [sym],
    )
    assert row is not None
    return row


def update_us_universe_symbol(
    db: DuckDBClient,
    symbol: str,
    **fields: Any,
) -> dict[str, Any]:
    """Partially update an existing symbol in `us_universe_symbols`."""
    sym = str(symbol or "").strip().upper()
    if not sym or len(sym) > 32:
        raise HTTPException(status_code=400, detail=f"无效的美股标的代码: {symbol!r}")

    existing = db.fetchone_dict(
        "SELECT symbol, name_cn, sector, asset_class, enabled, sort_order, updated_at "
        "FROM us_universe_symbols WHERE symbol = ?",
        [sym],
    )
    if existing is None:
        raise HTTPException(status_code=404, detail=f"标的 {sym} 不在美股精锐池中")

    allowed = ("name_cn", "sector", "asset_class", "enabled", "sort_order")
    updates: list[str] = []
    params: list[Any] = []
    for key in allowed:
        if key not in fields or fields[key] is None:
            continue
        val = fields[key]
        if key == "name_cn":
            val = str(val).strip()[:64]
            if not val:
                raise HTTPException(status_code=400, detail="标的中文名称不能为空")
        elif key == "sector":
            val = str(val).strip()[:64]
        elif key == "asset_class":
            val = str(val).strip().upper()
            if val not in _VALID_ASSET_CLASSES:
                raise HTTPException(status_code=400, detail=f"不支持的资产类别: {val}")
        elif key == "enabled":
            val = bool(val)
        elif key == "sort_order":
            val = int(val)
        updates.append(f"{key} = ?")
        params.append(val)

    if updates:
        updates.append("updated_at = CURRENT_TIMESTAMP")
        params.append(sym)
        db.execute(
            f"UPDATE us_universe_symbols SET {', '.join(updates)} WHERE symbol = ?",
            params,
        )

    updated = db.fetchone_dict(
        "SELECT symbol, name_cn, sector, asset_class, enabled, sort_order, updated_at "
        "FROM us_universe_symbols WHERE symbol = ?",
        [sym],
    )
    assert updated is not None
    return updated


def delete_us_universe_symbol(db: DuckDBClient, symbol: str) -> dict[str, Any]:
    """Delete an existing symbol from `us_universe_symbols`."""
    sym = str(symbol or "").strip().upper()
    if not sym or len(sym) > 32:
        raise HTTPException(status_code=400, detail=f"无效的美股标的代码: {symbol!r}")

    existing = db.fetchone_dict(
        "SELECT symbol FROM us_universe_symbols WHERE symbol = ?",
        [sym],
    )
    if existing is None:
        raise HTTPException(status_code=404, detail=f"标的 {sym} 不在美股精锐池中")

    db.execute("DELETE FROM us_universe_symbols WHERE symbol = ?", [sym])
    return {"deleted": True, "symbol": sym}
