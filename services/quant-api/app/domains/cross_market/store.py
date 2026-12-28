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
    present = {name for name, in db.fetchall_tuples(
        "SELECT table_name FROM information_schema.tables WHERE table_schema='main' "
        "AND table_name IN ('us_sector_etf_daily','subtheme_daily_pulse')"
    )}
    for sql in DDL.strip().strip(";").split(";"):
        if sql.split()[5] not in present:
            db.execute(sql)


def rows(db, sql, params=()):
    try:
        return db.fetchall_dicts(sql, params)
    except duckdb.CatalogException:
        return []


def _value(key, value):
    if key.endswith("_json") and isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            pass
    return value


def upsert(db: DuckDBClient, table: str, data: list[dict[str, Any]]) -> int:
    if table not in ("us_sector_etf_daily", "subtheme_daily_pulse"):
        raise ValueError(table)
    if not data:
        return 0
    db = getattr(db, "olap", db)
    ensure_tables(db)
    columns = DDL.split(f"{table} (", 1)[1].split("PRIMARY KEY", 1)[0]
    shape = dict(re.findall(r"(\w+) (\w+)", columns))
    us = table == "us_sector_etf_daily"
    identity = "symbol" if us else "subtheme_code"
    fields = [k for k in shape if k != "updated_at" or not us]
    # US updated_at is download time. Pulse updated_at is the historical visibility cutoff.
    payload = json.dumps(data, allow_nan=False, default=str)
    cast = "SELECT unnest(json_transform(value, ?)) FROM json_each(?)"
    with db._lock:
        candidates = db.fetchall_tuples(
            f"""WITH incoming AS ({cast}) SELECT i, t FROM incoming i
                LEFT JOIN {table} t USING (trade_date, {identity})""",
            [json.dumps(shape), payload],
        )
        delta = [row for row, old in candidates if not old or any(
            _value(k, row[k]) != _value(k, old[k]) for k in fields
        )]
        if delta:
            db.execute(
                f"INSERT OR REPLACE INTO {table} {cast}",
                [json.dumps(shape), json.dumps(delta, allow_nan=False, default=str)],
            )
        return len(delta)
