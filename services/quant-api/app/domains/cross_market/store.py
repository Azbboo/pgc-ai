"""Only the analytical writer creates these tables. API readers tolerate legacy snapshots."""

import json
import re
from typing import Any

import duckdb

from app.storage.duckdb_client import DuckDBClient

DDL = """
CREATE TABLE IF NOT EXISTS us_sector_etf_daily (
    trade_date DATE, symbol VARCHAR, name_cn VARCHAR, asset_kind VARCHAR, subtheme_code VARCHAR,
    open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE, prev_close DOUBLE, pct_chg DOUBLE, volume DOUBLE,
    ret_5d DOUBLE, ret_20d DOUBLE, vol_ratio_5d DOUBLE, above_ma10 BOOLEAN, above_ma20 BOOLEAN,
    source VARCHAR, updated_at TIMESTAMP, PRIMARY KEY (trade_date, symbol)
);

CREATE TABLE IF NOT EXISTS subtheme_daily_pulse (
    trade_date DATE, subtheme_code VARCHAR, subtheme_name VARCHAR, member_count INTEGER,
    adv_count INTEGER, red_ratio_pct DOUBLE, avg_pct DOUBLE, median_pct DOUBLE,
    rs_1d_pct DOUBLE, rs_5d_pct DOUBLE, rs_20d_pct DOUBLE, amount_yi DOUBLE, vol_ratio_5d DOUBLE,
    mf_net_yi DOUBLE, mf_net_5d_yi DOUBLE, zt_cnt INTEGER, strategy_cluster_cnt INTEGER,
    strategy_cluster_symbols_json VARCHAR, catalyst_cnt_72h INTEGER, us_etf_symbol VARCHAR,
    us_trade_date DATE, us_etf_ret_1d DOUBLE, us_etf_ret_5d DOUBLE, us_etf_ret_20d DOUBLE,
    rank_today INTEGER, rank_delta_3d INTEGER, early_ignition_score DOUBLE, stage VARCHAR,
    top_members_json VARCHAR, signal_reasons_json VARCHAR, updated_at TIMESTAMP,
    PRIMARY KEY (trade_date, subtheme_code)
);
"""


def ensure_tables(db: DuckDBClient) -> None:
    for sql in DDL.strip().strip(";").split(";"):
        db.execute(sql)


def rows(db, sql, params=()):
    try:
        return db.fetchall_dicts(sql, params)
    except duckdb.CatalogException:
        return []


def upsert(db: DuckDBClient, table: str, data: list[dict[str, Any]]) -> None:
    if table not in ("us_sector_etf_daily", "subtheme_daily_pulse"):
        raise ValueError(table)
    if not data:
        return
    ensure_tables(db)
    # One statement per batch so a publication never sees a partially updated universe.
    payload = json.dumps(data, ensure_ascii=False, allow_nan=False, default=str)
    columns = DDL.split(f"{table} (", 1)[1].split("PRIMARY KEY", 1)[0]
    shape = dict(re.findall(r"(\w+) (\w+)", columns))
    db.execute(
        f"""INSERT OR REPLACE INTO {table}
        SELECT unnest(json_transform(value, ?)) FROM json_each(?)""",
        [json.dumps(shape), payload],
    )
