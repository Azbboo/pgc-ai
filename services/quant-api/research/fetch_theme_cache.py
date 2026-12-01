"""Fetch and cache full historical curated theme (themedaily_jx / thememembers_jx)
and Tongdaxin sector/concept index (theme_daily / theme_members) data into research_market.duckdb.
"""

from __future__ import annotations

import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

SERVICE_ROOT = Path(__file__).resolve().parents[1]
if str(SERVICE_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVICE_ROOT))

from app.config import get_settings
from app.connectors.meoz_adapter import MeoZAdapter, MeoZError
from app.utils.math_safe import safe_float

DB_PATH = SERVICE_ROOT / "data" / "research_cache" / "research_market.duckdb"


def norm_code(raw: Any) -> str:
    s = str(raw or "").strip().upper()
    if "." in s:
        s = s.split(".")[0]
    d = "".join(ch for ch in s if ch.isdigit())
    return d.zfill(6) if d else s


def insert_df(con: duckdb.DuckDBPyConnection, table: str, cols: list[str], rows: list[tuple[Any, ...]]) -> None:
    if not rows:
        return
    df = pd.DataFrame(rows, columns=cols)
    con.register("_tmp_th_df", df)
    con.execute(f"INSERT INTO {table} SELECT * FROM _tmp_th_df")
    con.unregister("_tmp_th_df")


def init_theme_tables(con: duckdb.DuckDBPyConnection) -> None:
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS theme_jx_daily (
            trade_date VARCHAR,
            theme_symbol VARCHAR,
            theme_name VARCHAR,
            strength DOUBLE,
            pct_chg DOUBLE,
            chg_speed DOUBLE,
            amount DOUBLE,
            circ_mv DOUBLE,
            main_net_amount DOUBLE,
            big_order_net_amount DOUBLE,
            PRIMARY KEY (trade_date, theme_symbol)
        );
        CREATE TABLE IF NOT EXISTS theme_jx_members (
            snap_ym VARCHAR,
            theme_symbol VARCHAR,
            code VARCHAR,
            PRIMARY KEY (snap_ym, theme_symbol, code)
        );
        CREATE TABLE IF NOT EXISTS tdx_theme_daily (
            trade_date VARCHAR,
            theme_symbol VARCHAR,
            theme_name VARCHAR,
            theme_type VARCHAR,
            open DOUBLE,
            high DOUBLE,
            low DOUBLE,
            close DOUBLE,
            pct_chg DOUBLE,
            amount DOUBLE,
            PRIMARY KEY (trade_date, theme_symbol)
        );
        CREATE TABLE IF NOT EXISTS tdx_theme_members (
            theme_symbol VARCHAR,
            code VARCHAR,
            PRIMARY KEY (theme_symbol, code)
        );
        """
    )


def fetch_day_themes(td_iso: str, need_jx: bool, need_tdx: bool, cfg: Any) -> dict[str, Any]:
    td = td_iso.replace("-", "")
    ad = MeoZAdapter(settings=cfg)
    out: dict[str, Any] = {"trade_date": td_iso, "errors": []}
    try:
        if need_jx:
            try:
                rows = ad.query("themedaily_jx", params={"tradedate": td}, task_id=f"tjx-{td}")
                ded: dict[str, tuple[Any, ...]] = {}
                for r in rows:
                    ts = str(r.get("theme_symbol") or "").strip()
                    if not ts:
                        continue
                    ded[ts] = (
                        td_iso,
                        ts,
                        str(r.get("theme_name") or "").strip(),
                        safe_float(r.get("strength")),
                        safe_float(r.get("pct_chg")),
                        safe_float(r.get("chg_speed")),
                        safe_float(r.get("amount")),
                        safe_float(r.get("circ_mv")),
                        safe_float(r.get("main_net_amount")),
                        safe_float(r.get("big_order_net_amount")),
                    )
                out["jx"] = list(ded.values())
            except MeoZError as e:
                out["errors"].append(f"jx({td}): {e}")

        if need_tdx:
            try:
                rows = ad.query("theme_daily", params={"tradedate": td}, task_id=f"ttdx-{td}")
                ded2: dict[str, tuple[Any, ...]] = {}
                for r in rows:
                    ts = str(r.get("symbol") or "").strip()
                    if not ts:
                        continue
                    ded2[ts] = (
                        td_iso,
                        ts,
                        str(r.get("name") or "").strip(),
                        str(r.get("type") or "").strip(),
                        safe_float(r.get("open")),
                        safe_float(r.get("high")),
                        safe_float(r.get("low")),
                        safe_float(r.get("close")),
                        safe_float(r.get("pct_chg")),
                        safe_float(r.get("amount")),
                    )
                out["tdx"] = list(ded2.values())
            except MeoZError as e:
                out["errors"].append(f"tdx({td}): {e}")
    finally:
        ad.close()
    return out


def main() -> None:
    t0 = time.time()
    cfg = get_settings()
    con = duckdb.connect(str(DB_PATH))
    init_theme_tables(con)

    all_tds = [r[0] for r in con.execute("SELECT trade_date FROM trade_calendar ORDER BY td_idx").fetchall()]
    done_pairs = set(con.execute("SELECT dataset, trade_date FROM fetch_log").fetchall())

    # 1. Fetch daily theme performance (279 days)
    work = []
    for td in all_tds:
        nj = ("theme_jx_daily", td) not in done_pairs
        nt = ("tdx_theme_daily", td) not in done_pairs
        if nj or nt:
            work.append((td, nj, nt))

    print(f"[1/3] Fetching daily theme histories: {len(work)}/{len(all_tds)} days...", flush=True)
    errs = 0
    if work:
        done = 0
        with ThreadPoolExecutor(max_workers=6) as pool:
            futs = {pool.submit(fetch_day_themes, td, nj, nt, cfg): (td, nj, nt) for td, nj, nt in work}
            for fut in as_completed(futs):
                td, nj, nt = futs[fut]
                res = fut.result()
                if res["errors"]:
                    errs += len(res["errors"])
                    print(f"  WARN {td}: {res['errors']}", flush=True)
                if nj and "jx" in res:
                    con.execute("DELETE FROM theme_jx_daily WHERE trade_date = ?", [td])
                    insert_df(
                        con,
                        "theme_jx_daily",
                        ["trade_date", "theme_symbol", "theme_name", "strength", "pct_chg", "chg_speed", "amount", "circ_mv", "main_net_amount", "big_order_net_amount"],
                        res["jx"],
                    )
                    con.execute("INSERT OR REPLACE INTO fetch_log VALUES (?, ?, ?)", ["theme_jx_daily", td, len(res["jx"])])
                if nt and "tdx" in res:
                    con.execute("DELETE FROM tdx_theme_daily WHERE trade_date = ?", [td])
                    insert_df(
                        con,
                        "tdx_theme_daily",
                        ["trade_date", "theme_symbol", "theme_name", "theme_type", "open", "high", "low", "close", "pct_chg", "amount"],
                        res["tdx"],
                    )
                    con.execute("INSERT OR REPLACE INTO fetch_log VALUES (?, ?, ?)", ["tdx_theme_daily", td, len(res["tdx"])])
                done += 1
                if done % 50 == 0 or done == len(work):
                    print(f"  Progress: {done}/{len(work)} days ({time.time()-t0:.1f}s)", flush=True)

    # 2. Fetch monthly snapshots of thememembers_jx (last trade day of each month) to prevent membership drift
    ym_last: dict[str, str] = {}
    for td in all_tds:
        ym_last[td[:7]] = td
    existing_yms = {r[0] for r in con.execute("SELECT DISTINCT snap_ym FROM theme_jx_members").fetchall()}
    ad = MeoZAdapter(settings=cfg)
    try:
        print(f"[2/3] Fetching monthly thememembers_jx snapshots ({len(ym_last)} months)...", flush=True)
        for ym, snap_td in sorted(ym_last.items()):
            if ym in existing_yms:
                continue
            try:
                rows = ad.query("thememembers_jx", params={"tradedate": snap_td.replace("-", "")}, task_id=f"tmjx-{ym}")
                pairs = set()
                for r in rows:
                    ts = str(r.get("theme_symbol") or "").strip()
                    syms = r.get("symbols") or []
                    if ts and isinstance(syms, list):
                        for s in syms:
                            c = norm_code(s)
                            if len(c) == 6:
                                pairs.add((ym, ts, c))
                if pairs:
                    con.execute("DELETE FROM theme_jx_members WHERE snap_ym = ?", [ym])
                    insert_df(con, "theme_jx_members", ["snap_ym", "theme_symbol", "code"], list(pairs))
                print(f"  {ym} ({snap_td}): {len(pairs):,d} (theme, stock) edges", flush=True)
            except MeoZError as e:
                print(f"  WARN tmjx {ym}: {e}", flush=True)

        # 3. Fetch tdx theme_members (once)
        tdx_cnt = con.execute("SELECT COUNT(*) FROM tdx_theme_members").fetchall()[0][0]
        if tdx_cnt == 0:
            print("[3/3] Fetching tdx theme_members...", flush=True)
            rows = ad.query("theme_members", params={}, task_id="tm-tdx")
            pairs2 = set()
            for r in rows:
                ts = str(r.get("theme_symbol") or "").strip()
                syms = r.get("symbols") or []
                if ts and isinstance(syms, list):
                    for s in syms:
                        c = norm_code(s)
                        if len(c) == 6:
                            pairs2.add((ts, c))
            insert_df(con, "tdx_theme_members", ["theme_symbol", "code"], list(pairs2))
            print(f"  tdx_theme_members: {len(pairs2):,d} edges", flush=True)
    finally:
        ad.close()

    print("\n=== Theme Cache Summary ===", flush=True)
    for tbl in ["theme_jx_daily", "theme_jx_members", "tdx_theme_daily", "tdx_theme_members"]:
        cnt = con.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
        print(f"  {tbl:20s}: {cnt:10,d} rows", flush=True)
    print(f"Elapsed: {time.time()-t0:.1f}s | errors={errs}", flush=True)
    con.close()


if __name__ == "__main__":
    main()
