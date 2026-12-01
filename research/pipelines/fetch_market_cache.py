"""Batch-fetch and cache full historical A-share market data for pool research via MeoZAdapter.

Stores all raw datasets in an isolated local DuckDB database:
  services/quant-api/data/research_cache/research_market.duckdb

Fully resumable per (table, trade_date). Never logs or echoes credentials.
"""

from __future__ import annotations

import argparse
import re
import sys
import time
import zipfile
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

from paths import ARTIFACTS_DIR as CACHE_DIR
from paths import DB_PATH, ensure_quant_api_on_path, resolve_input_xlsx

SERVICE_ROOT = ensure_quant_api_on_path()

from app.config import get_settings
from app.connectors.meoz_adapter import MeoZAdapter, MeoZError
from app.utils.math_safe import safe_float
START_DATE = "20251009"
END_DATE = "20261130"
NS = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


def norm_code(raw: Any) -> str:
    s = str(raw or "").strip().upper()
    if "." in s:
        s = s.split(".")[0]
    digits = "".join(ch for ch in s if ch.isdigit())
    return digits.zfill(6) if digits else s


def code_to_symbol(code: str) -> str:
    c = norm_code(code)
    if c.startswith(("6", "9")):
        return f"{c}.SH"
    if c.startswith(("0", "3")):
        return f"{c}.SZ"
    return f"{c}.BJ"


def fmt_iso(yyyymmdd: Any) -> str:
    s = str(yyyymmdd or "").replace("-", "").strip()[:8]
    if len(s) == 8 and s.isdigit():
        return f"{s[:4]}-{s[4:6]}-{s[6:8]}"
    return s


def _col_to_idx(cell_ref: str) -> int:
    m = re.match(r"([A-Z]+)", cell_ref)
    if not m:
        return 0
    idx = 0
    for ch in m.group(1):
        idx = idx * 26 + (ord(ch) - ord("A") + 1)
    return idx - 1


def _excel_serial_to_str(val: float) -> str:
    dt = datetime(1899, 12, 30) + timedelta(days=val)
    if dt.microsecond >= 500000:
        dt = dt + timedelta(seconds=1)
    dt = dt.replace(microsecond=0)
    if dt.hour == 0 and dt.minute == 0 and dt.second == 0:
        return dt.strftime("%Y-%m-%d")
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def load_pool_xlsx(path: Path, sheet_name: str = "全量明细") -> list[dict[str, Any]]:
    with zipfile.ZipFile(path) as zf:
        names = zf.namelist()
        shared: list[str] = []
        if "xl/sharedStrings.xml" in names:
            root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in root.findall("s:si", NS):
                shared.append("".join(t.text or "" for t in si.iter("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t")))

        date_styles: set[int] = set()
        if "xl/styles.xml" in names:
            sroot = ET.fromstring(zf.read("xl/styles.xml"))
            custom_date: set[int] = set()
            nf_el = sroot.find("s:numFmts", NS)
            if nf_el is not None:
                for nf in nf_el.findall("s:numFmt", NS):
                    code = nf.attrib.get("formatCode", "").lower()
                    if any(tok in code for tok in ("yy", "mm", "dd", "hh")):
                        custom_date.add(int(nf.attrib.get("numFmtId", -1)))
            builtin = set(range(14, 23)) | set(range(45, 48))
            xfs = sroot.find("s:cellXfs", NS)
            if xfs is not None:
                for i, xf in enumerate(xfs.findall("s:xf", NS)):
                    fid = int(xf.attrib.get("numFmtId", 0))
                    if fid in builtin or fid in custom_date:
                        date_styles.add(i)

        wb = ET.fromstring(zf.read("xl/workbook.xml"))
        rels = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
        rel_map = {r.attrib["Id"]: r.attrib["Target"] for r in rels}

        target = None
        for sh in wb.findall(".//s:sheet", NS):
            if sh.attrib["name"] == sheet_name:
                rid = sh.attrib["{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"]
                t = rel_map[rid].lstrip("/")
                target = t if t.startswith("xl/") else f"xl/{t}"
                break
        if not target:
            raise ValueError(f"Sheet {sheet_name} not found in {path}")

        sh_root = ET.fromstring(zf.read(target))
        rows: list[list[str]] = []
        for row_el in sh_root.findall(".//s:sheetData/s:row", NS):
            row_vals: dict[int, str] = {}
            max_c = -1
            for c in row_el.findall("s:c", NS):
                ci = _col_to_idx(c.attrib.get("r", ""))
                max_c = max(max_c, ci)
                ctype = c.attrib.get("t", "")
                style = int(c.attrib.get("s", -1)) if "s" in c.attrib else -1
                v_el = c.find("s:v", NS)
                is_el = c.find("s:is", NS)
                val = ""
                if ctype == "s" and v_el is not None and v_el.text is not None:
                    val = shared[int(v_el.text)]
                elif ctype == "inlineStr" and is_el is not None:
                    val = "".join(t.text or "" for t in is_el.iter("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t"))
                elif v_el is not None and v_el.text is not None:
                    raw = v_el.text
                    if ctype in ("", "n") and style in date_styles:
                        val = _excel_serial_to_str(float(raw))
                    else:
                        val = raw
                row_vals[ci] = val
            if max_c >= 0:
                rows.append([row_vals.get(i, "") for i in range(max_c + 1)])

    headers = rows[0]
    out: list[dict[str, Any]] = []
    for idx, r in enumerate(rows[1:], start=1):
        rec = {headers[i]: (r[i] if i < len(r) else "") for i in range(len(headers))}
        raw_ts = str(rec.get("入池时间", "")).strip()
        if re.match(r"^\d+(\.\d+)?$", raw_ts):
            raw_ts = _excel_serial_to_str(float(raw_ts))
        entry_date = raw_ts[:10]
        entry_hhmm = raw_ts[11:16] if len(raw_ts) >= 16 else ""
        raw_price = str(rec.get("入池价格（元）", "")).strip()
        price = float(raw_price) if raw_price else None
        code = norm_code(rec.get("股票代码", ""))
        out.append(
            {
                "row_id": idx,
                "entry_ts": raw_ts,
                "entry_date": entry_date,
                "entry_hhmm": entry_hhmm,
                "entry_price": price,
                "pool_type": str(rec.get("池类型", "")).strip(),
                "code": code,
                "symbol": code_to_symbol(code),
                "name": str(rec.get("股票名称", "")).strip(),
            }
        )
    return out


def init_schema(con: duckdb.DuckDBPyConnection) -> None:
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS pool_entries (
            row_id INTEGER PRIMARY KEY,
            entry_ts VARCHAR,
            entry_date VARCHAR,
            entry_hhmm VARCHAR,
            entry_price DOUBLE,
            pool_type VARCHAR,
            code VARCHAR,
            symbol VARCHAR,
            name VARCHAR
        );
        CREATE TABLE IF NOT EXISTS trade_calendar (
            td_idx INTEGER PRIMARY KEY,
            trade_date VARCHAR UNIQUE,
            pretrade_date VARCHAR
        );
        CREATE TABLE IF NOT EXISTS stock_basic (
            code VARCHAR PRIMARY KEY,
            symbol VARCHAR,
            name VARCHAR,
            industry VARCHAR,
            market VARCHAR,
            exchange VARCHAR
        );
        CREATE TABLE IF NOT EXISTS index_daily (
            trade_date VARCHAR,
            code VARCHAR,
            open DOUBLE,
            high DOUBLE,
            low DOUBLE,
            close DOUBLE,
            pre_close DOUBLE,
            pct_chg DOUBLE,
            amount DOUBLE,
            PRIMARY KEY (trade_date, code)
        );
        CREATE TABLE IF NOT EXISTS market_emotion (
            trade_date VARCHAR PRIMARY KEY,
            up_cnt INTEGER,
            flat_cnt INTEGER,
            down_cnt INTEGER,
            amount_yi DOUBLE,
            amount_diff_yi DOUBLE,
            mf_main_yi DOUBLE,
            mf_auction_yi DOUBLE,
            zt_cnt INTEGER,
            zt_non_yizi INTEGER,
            dt_cnt INTEGER,
            break_cnt INTEGER,
            break_rate DOUBLE,
            l1_cnt INTEGER,
            l2_cnt INTEGER,
            l3_cnt INTEGER,
            l2up_cnt INTEGER,
            l3up_cnt INTEGER,
            l4up_cnt INTEGER,
            l2up_rate DOUBLE,
            deep_retrace_cnt INTEGER,
            promo_cand_cnt INTEGER,
            promo_rate DOUBLE
        );
        CREATE TABLE IF NOT EXISTS daily_bars (
            trade_date VARCHAR,
            code VARCHAR,
            name VARCHAR,
            open DOUBLE,
            high DOUBLE,
            low DOUBLE,
            close DOUBLE,
            pct_chg DOUBLE,
            vol DOUBLE,
            amount DOUBLE,
            PRIMARY KEY (trade_date, code)
        );
        CREATE TABLE IF NOT EXISTS adj_factors (
            trade_date VARCHAR,
            code VARCHAR,
            adj_factor DOUBLE,
            PRIMARY KEY (trade_date, code)
        );
        CREATE TABLE IF NOT EXISTS daily_valuation (
            trade_date VARCHAR,
            code VARCHAR,
            turnover_rate DOUBLE,
            turnover_rate_f DOUBLE,
            volume_ratio DOUBLE,
            circ_mv DOUBLE,
            free_mv DOUBLE,
            PRIMARY KEY (trade_date, code)
        );
        CREATE TABLE IF NOT EXISTS daily_auction (
            trade_date VARCHAR,
            code VARCHAR,
            m_price DOUBLE,
            auc_pct_chg DOUBLE,
            auc_amt DOUBLE,
            auc_vol DOUBLE,
            auc_to_pre_vol_pct DOUBLE,
            auc_to_pre_auc_vol_ratio DOUBLE,
            auc_turnover_rate DOUBLE,
            open_bid_pct DOUBLE,
            PRIMARY KEY (trade_date, code)
        );
        CREATE TABLE IF NOT EXISTS limit_pool (
            trade_date VARCHAR,
            code VARCHAR,
            limit_type VARCHAR,
            is_break BOOLEAN,
            limit_times INTEGER,
            fd_amount DOUBLE,
            first_time VARCHAR,
            open_times INTEGER,
            close DOUBLE,
            pct_chg DOUBLE,
            amount DOUBLE,
            PRIMARY KEY (trade_date, code)
        );
        CREATE TABLE IF NOT EXISTS fetch_log (
            dataset VARCHAR,
            trade_date VARCHAR,
            row_count INTEGER,
            PRIMARY KEY (dataset, trade_date)
        );
        """
    )


def fetch_one_day_bundle(td_iso: str, needed: set[str], cfg: Any) -> dict[str, Any]:
    td = td_iso.replace("-", "")
    ad = MeoZAdapter(settings=cfg)
    result: dict[str, Any] = {"trade_date": td_iso, "errors": []}
    try:
        if "daily_bars" in needed:
            try:
                rows = ad.query(
                    "daily",
                    params={"tradedate": td},
                    fields="tradedate,symbol,name,open,high,low,close,pct_chg,vol,amount",
                    task_id=f"r-daily-{td}",
                )
                result["daily_bars"] = [
                    (
                        td_iso,
                        norm_code(r.get("symbol")),
                        str(r.get("name") or "")[:32],
                        safe_float(r.get("open")),
                        safe_float(r.get("high")),
                        safe_float(r.get("low")),
                        safe_float(r.get("close")),
                        safe_float(r.get("pct_chg")),
                        safe_float(r.get("vol")),
                        safe_float(r.get("amount")),
                    )
                    for r in rows
                    if safe_float(r.get("close")) > 0
                ]
            except MeoZError as e:
                result["errors"].append(f"daily({td}): {e}")

        if "adj_factors" in needed:
            try:
                rows = ad.query(
                    "adj_factor",
                    params={"tradedate": td},
                    fields="tradedate,symbol,adj_factor",
                    task_id=f"r-adj-{td}",
                )
                result["adj_factors"] = [
                    (td_iso, norm_code(r.get("symbol")), safe_float(r.get("adj_factor"), 1.0))
                    for r in rows
                    if r.get("symbol")
                ]
            except MeoZError as e:
                result["errors"].append(f"adj({td}): {e}")

        if "daily_valuation" in needed:
            try:
                rows = ad.query(
                    "valuation",
                    params={"tradedate": td},
                    fields="tradedate,symbol,turnover_rate,turnover_rate_f,volume_ratio,circ_mv,free_mv",
                    task_id=f"r-val-{td}",
                )
                result["daily_valuation"] = [
                    (
                        td_iso,
                        norm_code(r.get("symbol")),
                        safe_float(r.get("turnover_rate")),
                        safe_float(r.get("turnover_rate_f")),
                        safe_float(r.get("volume_ratio")),
                        safe_float(r.get("circ_mv")),
                        safe_float(r.get("free_mv")),
                    )
                    for r in rows
                    if r.get("symbol")
                ]
            except MeoZError as e:
                result["errors"].append(f"val({td}): {e}")

        if "daily_auction" in needed:
            try:
                rows = ad.query(
                    "daily_auc",
                    params={"tradedate": td},
                    fields="tradedate,symbol,m_price,auc_pct_chg,auc_amt,auc_vol,auc_to_pre_vol_pct,auc_to_pre_auc_vol_ratio,auc_turnover_rate,open_bid_pct",
                    task_id=f"r-auc-{td}",
                )
                result["daily_auction"] = [
                    (
                        td_iso,
                        norm_code(r.get("symbol")),
                        safe_float(r.get("m_price")),
                        safe_float(r.get("auc_pct_chg")),
                        safe_float(r.get("auc_amt")),
                        safe_float(r.get("auc_vol")),
                        safe_float(r.get("auc_to_pre_vol_pct")),
                        safe_float(r.get("auc_to_pre_auc_vol_ratio")),
                        safe_float(r.get("auc_turnover_rate")),
                        safe_float(r.get("open_bid_pct")),
                    )
                    for r in rows
                    if r.get("symbol")
                ]
            except MeoZError as e:
                result["errors"].append(f"auc({td}): {e}")

        if "limit_pool" in needed:
            try:
                rows = ad.query(
                    "limit_pool",
                    params={"tradedate": td},
                    task_id=f"r-lp-{td}",
                )
                dedup: dict[str, tuple[Any, ...]] = {}
                for r in rows:
                    c = norm_code(r.get("symbol"))
                    if not c:
                        continue
                    ltype = str(r.get("type") or r.get("limit_type") or "u")
                    dedup[c] = (
                        td_iso,
                        c,
                        ltype,
                        bool(r.get("is_break")),
                        int(safe_float(r.get("limit_times"), 1)),
                        safe_float(r.get("fd_amount")),
                        str(r.get("first_time") or ""),
                        int(safe_float(r.get("open_times"), 0)),
                        safe_float(r.get("close")),
                        safe_float(r.get("pct_chg")),
                        safe_float(r.get("amount")),
                    )
                result["limit_pool"] = list(dedup.values())
            except MeoZError as e:
                result["errors"].append(f"lp({td}): {e}")
    finally:
        ad.close()
    return result


def _insert_rows_fast(con: duckdb.DuckDBPyConnection, table: str, cols: list[str], rows: list[tuple[Any, ...]]) -> None:
    if not rows:
        return
    df = pd.DataFrame(rows, columns=cols)
    con.register("_tmp_batch_df", df)
    con.execute(f"INSERT INTO {table} SELECT * FROM _tmp_batch_df")
    con.unregister("_tmp_batch_df")


def main() -> None:
    parser = argparse.ArgumentParser(description="Build local research DuckDB cache from pool Excel + MeoZ.")
    parser.add_argument("--input-file", default=None, help="Path to pool entries .xlsx file")
    parser.add_argument("--sheet-name", default="全量明细", help="Worksheet name inside the Excel file")
    args = parser.parse_args()

    xlsx_path = resolve_input_xlsx(args.input_file)
    t_start = time.time()
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cfg = get_settings()
    if not cfg.has_meoz_api_key():
        raise RuntimeError("MEOZ_API_KEY not found")

    con = duckdb.connect(str(DB_PATH))
    init_schema(con)

    # 1. Load pool entries from Excel
    pool_rows = load_pool_xlsx(xlsx_path, sheet_name=args.sheet_name)
    con.execute("DELETE FROM pool_entries")
    con.executemany(
        "INSERT INTO pool_entries VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (
                r["row_id"],
                r["entry_ts"],
                r["entry_date"],
                r["entry_hhmm"],
                r["entry_price"],
                r["pool_type"],
                r["code"],
                r["symbol"],
                r["name"],
            )
            for r in pool_rows
        ],
    )
    print(f"[1/5] Loaded {len(pool_rows)} pool_entries from {xlsx_path.name}", flush=True)

    ad = MeoZAdapter(settings=cfg)
    try:
        # 2. Trade calendar
        cal = ad.query("tradecal", params={"startdate": START_DATE, "enddate": END_DATE}, task_id="r-cal")
        cal_dates = sorted(
            {(fmt_iso(r.get("cal_date")), fmt_iso(r.get("pretrade_date"))) for r in cal if str(r.get("is_open", "1")) == "1"}
        )
        con.execute("DELETE FROM trade_calendar")
        con.executemany(
            "INSERT INTO trade_calendar VALUES (?, ?, ?)",
            [(i, d, pd_) for i, (d, pd_) in enumerate(cal_dates)],
        )
        all_tds = [d for d, _ in cal_dates]
        print(f"[2/5] Loaded trade_calendar: {len(all_tds)} days ({all_tds[0]} ~ {all_tds[-1]})", flush=True)

        # 3. Stock basic
        if con.execute("SELECT COUNT(*) FROM stock_basic").fetchone()[0] < 5000:
            sb = ad.query("stockbasic", params={"list_status": "L"}, fields="code,symbol,name,industry,market,exchange", task_id="r-sb")
            con.execute("DELETE FROM stock_basic")
            dedup_sb: dict[str, tuple[Any, ...]] = {}
            for r in sb:
                c = norm_code(r.get("code") or r.get("symbol"))
                if c:
                    dedup_sb[c] = (
                        c,
                        str(r.get("symbol") or code_to_symbol(c)),
                        str(r.get("name") or ""),
                        str(r.get("industry") or ""),
                        str(r.get("market") or ""),
                        str(r.get("exchange") or ""),
                    )
            con.executemany("INSERT INTO stock_basic VALUES (?, ?, ?, ?, ?, ?)", list(dedup_sb.values()))
        sb_cnt = con.execute("SELECT COUNT(*) FROM stock_basic").fetchone()[0]
        print(f"[3/5] stock_basic cached: {sb_cnt} stocks", flush=True)

        # 4. Index daily & market emotion (range calls)
        if con.execute("SELECT COUNT(*) FROM index_daily").fetchone()[0] < len(all_tds) * 3:
            idx_rows = ad.query(
                "indexdaily",
                params={"startdate": START_DATE, "enddate": END_DATE, "symbols": "000001.SH,399006.SZ,000688.SH,399300.SZ"},
                fields="tradedate,code,open,high,low,close,pre_close,pct_chg,amount",
                task_id="r-idx",
            )
            con.execute("DELETE FROM index_daily")
            dedup_idx: dict[tuple[str, str], tuple[Any, ...]] = {}
            for r in idx_rows:
                td = fmt_iso(r.get("tradedate"))
                code = str(r.get("code") or r.get("symbol") or "")
                if td and code:
                    dedup_idx[(td, code)] = (
                        td,
                        code,
                        safe_float(r.get("open")),
                        safe_float(r.get("high")),
                        safe_float(r.get("low")),
                        safe_float(r.get("close")),
                        safe_float(r.get("pre_close")),
                        safe_float(r.get("pct_chg")),
                        safe_float(r.get("amount")),
                    )
            con.executemany("INSERT INTO index_daily VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", list(dedup_idx.values()))

        if con.execute("SELECT COUNT(*) FROM market_emotion").fetchone()[0] < len(all_tds) - 2:
            emo_rows = ad.query("emoindic_daily", params={"startdate": START_DATE, "enddate": END_DATE}, task_id="r-emo")
            con.execute("DELETE FROM market_emotion")
            dedup_emo: dict[str, tuple[Any, ...]] = {}
            for r in emo_rows:
                td = fmt_iso(r.get("tradedate"))
                if not td:
                    continue
                dedup_emo[td] = (
                    td,
                    int(safe_float(r.get("s2"))),
                    int(safe_float(r.get("s3"))),
                    int(safe_float(r.get("s5"))),
                    safe_float(r.get("am")) / 1e8,
                    safe_float(r.get("am_diff")) / 1e8,
                    safe_float(r.get("mf_main")) / 1e8,
                    safe_float(r.get("mf_auction_main")) / 1e8,
                    int(safe_float(r.get("u"))),
                    int(safe_float(r.get("u5"))),
                    int(safe_float(r.get("u6"))),
                    int(safe_float(r.get("d3"))),
                    safe_float(r.get("fp108")),
                    int(safe_float(r.get("l1"))),
                    int(safe_float(r.get("l2"))),
                    int(safe_float(r.get("l3"))),
                    int(safe_float(r.get("l2up"))),
                    int(safe_float(r.get("l3up"))),
                    int(safe_float(r.get("l4up"))),
                    safe_float(r.get("l2up_rate")),
                    int(safe_float(r.get("deep_retrace_count"))),
                    int(safe_float(r.get("promotion_candidate_count"))),
                    safe_float(r.get("l22")),
                )
            con.executemany("INSERT INTO market_emotion VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", list(dedup_emo.values()))
        print(
            f"[4/5] index_daily={con.execute('SELECT COUNT(*) FROM index_daily').fetchone()[0]}, "
            f"market_emotion={con.execute('SELECT COUNT(*) FROM market_emotion').fetchone()[0]}",
            flush=True,
        )
    finally:
        ad.close()

    # 5. Per-date full-market datasets (resumable)
    datasets = ["daily_bars", "adj_factors", "daily_valuation", "daily_auction", "limit_pool"]
    done_pairs = set(con.execute("SELECT dataset, trade_date FROM fetch_log").fetchall())
    work_items: list[tuple[str, set[str]]] = []
    for td in all_tds:
        needed = {ds for ds in datasets if (ds, td) not in done_pairs}
        if needed:
            work_items.append((td, needed))

    print(f"[5/5] Fetching per-date market bundles: {len(work_items)} / {len(all_tds)} days remaining...", flush=True)
    completed = 0
    total_errs = 0
    if work_items:
        with ThreadPoolExecutor(max_workers=6) as pool:
            futs = {pool.submit(fetch_one_day_bundle, td, needed, cfg): (td, needed) for td, needed in work_items}
            for fut in as_completed(futs):
                td, needed = futs[fut]
                res = fut.result()
                if res["errors"]:
                    total_errs += len(res["errors"])
                    print(f"  WARN {td}: {res['errors']}", flush=True)

                for ds in needed:
                    rows = res.get(ds)
                    if rows is None:
                        continue
                    # Only mark fetched if no error for that dataset
                    if ds == "daily_bars" and len(rows) > 0:
                        ded = list({r[1]: r for r in rows}.values())
                        con.execute("DELETE FROM daily_bars WHERE trade_date = ?", [td])
                        _insert_rows_fast(con, "daily_bars", ["trade_date", "code", "name", "open", "high", "low", "close", "pct_chg", "vol", "amount"], ded)
                        con.execute("INSERT OR REPLACE INTO fetch_log VALUES (?, ?, ?)", [ds, td, len(ded)])
                    elif ds == "adj_factors" and len(rows) > 0:
                        ded = list({r[1]: r for r in rows}.values())
                        con.execute("DELETE FROM adj_factors WHERE trade_date = ?", [td])
                        _insert_rows_fast(con, "adj_factors", ["trade_date", "code", "adj_factor"], ded)
                        con.execute("INSERT OR REPLACE INTO fetch_log VALUES (?, ?, ?)", [ds, td, len(ded)])
                    elif ds == "daily_valuation" and len(rows) > 0:
                        ded = list({r[1]: r for r in rows}.values())
                        con.execute("DELETE FROM daily_valuation WHERE trade_date = ?", [td])
                        _insert_rows_fast(con, "daily_valuation", ["trade_date", "code", "turnover_rate", "turnover_rate_f", "volume_ratio", "circ_mv", "free_mv"], ded)
                        con.execute("INSERT OR REPLACE INTO fetch_log VALUES (?, ?, ?)", [ds, td, len(ded)])
                    elif ds == "daily_auction" and len(rows) > 0:
                        ded = list({r[1]: r for r in rows}.values())
                        con.execute("DELETE FROM daily_auction WHERE trade_date = ?", [td])
                        _insert_rows_fast(con, "daily_auction", ["trade_date", "code", "m_price", "auc_pct_chg", "auc_amt", "auc_vol", "auc_to_pre_vol_pct", "auc_to_pre_auc_vol_ratio", "auc_turnover_rate", "open_bid_pct"], ded)
                        con.execute("INSERT OR REPLACE INTO fetch_log VALUES (?, ?, ?)", [ds, td, len(ded)])
                    elif ds == "limit_pool":
                        con.execute("DELETE FROM limit_pool WHERE trade_date = ?", [td])
                        if rows:
                            _insert_rows_fast(con, "limit_pool", ["trade_date", "code", "limit_type", "is_break", "limit_times", "fd_amount", "first_time", "open_times", "close", "pct_chg", "amount"], rows)
                        con.execute("INSERT OR REPLACE INTO fetch_log VALUES (?, ?, ?)", [ds, td, len(rows)])

                completed += 1
                if completed % 25 == 0 or completed == len(work_items):
                    print(f"  Progress: {completed}/{len(work_items)} days ({time.time()-t_start:.1f}s)", flush=True)

    # Final verification
    print("\n=== Cache Summary ===", flush=True)
    for tbl in ["pool_entries", "trade_calendar", "stock_basic", "index_daily", "market_emotion", "daily_bars", "adj_factors", "daily_valuation", "daily_auction", "limit_pool"]:
        cnt = con.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
        print(f"  {tbl:18s}: {cnt:10,d} rows", flush=True)
    for ds in datasets:
        dc = con.execute("SELECT COUNT(*) FROM fetch_log WHERE dataset = ?", [ds]).fetchone()[0]
        print(f"  fetch_log[{ds:15s}]: {dc}/{len(all_tds)} days", flush=True)
    print(f"Total elapsed: {time.time()-t_start:.1f}s | errors={total_errs}", flush=True)
    con.close()


if __name__ == "__main__":
    main()
