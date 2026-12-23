"""ADR-007 Phase 1 Fundamental Risk & Unified 3-Level Sector Member Map Hydrator.

Separated from `dual_engine_hydrator.py` to keep every module cleanly under 500 lines:
  - `hydrate_stock_fundamental_risk`: ST / suspend / ROE / forecast / disclosure / holders / CNINFO risk
  - `hydrate_sector_member_map`: unified SUPER / INDUSTRY / CONCEPT mapping (fixing KPL<->JX drift)
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

from app.config import Settings, get_settings
from app.connectors.meoz_adapter import MeoZAdapter, MeoZError, MeoZForbiddenError
from app.domains.market.directory_service import normalize_symbol
from app.domains.market.industry_history import industries_at
from app.domains.market.pulse_fields import observed
from app.domains.sector.super_sectors import (
    resolve_super_sector_for_industry,
    resolve_super_sector_for_theme_name,
)
from app.infra.redis_client import get_redis_runtime
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float

logger = logging.getLogger("pgc_ai.fundamental_sector_hydrator")
_CAP_BLOCK_TTL = 6 * 3600.0

_NEGATIVE_FORECAST_TOKENS = ("首亏", "续亏", "略减", "预减", "增亏", "亏损")
_CNINFO_MAJOR_RISK_TOKENS = ("减持", "立案", "退市", "警示", "ST", "冻结", "违约", "诉讼")


def _to_iso_date(raw: Any) -> str:
    txt = str(raw or "").replace("-", "").strip()[:8]
    if len(txt) == 8 and txt.isdigit():
        return f"{txt[:4]}-{txt[4:6]}-{txt[6:8]}"
    return ""


def _report_period(row: dict[str, Any]) -> str:
    return str(row.get("report_date") or row.get("period") or row.get("end_date") or row.get("report_period") or "")[:16]


def _snapshot_rows(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    # Earlier quarters arrive first. Replace a whole row so missing new fields cannot inherit stale values.
    result = {}
    for row in rows:
        symbol = normalize_symbol(str(row.get("symbol") or row.get("ts_code") or row.get("code") or ""))
        if symbol:
            result[symbol] = row
    return result


def _safe_adapter_call(
    cfg: Settings,
    apiname: str,
    fn: Callable[[], list[dict[str, Any]]],
) -> tuple[list[dict[str, Any]], bool]:
    rt = get_redis_runtime(cfg)
    block_key = f"pgc:meoz:cap:blocked:{apiname}"
    if rt.get_json(block_key):
        return [], False
    try:
        rows = fn()
        return (rows if isinstance(rows, list) else []), True
    except MeoZForbiddenError:
        rt.set_json(block_key, {"blocked": True}, ttl_seconds=_CAP_BLOCK_TTL)
        logger.info("MeoZ endpoint %s returned 403; cached 6h graceful downgrade.", apiname)
        return [], False
    except MeoZError as exc:
        logger.warning("MeoZ query %s failed (status %s)", apiname, exc.status_code)
        return [], False


def hydrate_stock_fundamental_risk(
    db: DuckDBClient,
    adapter: MeoZAdapter | None,
    as_of_date: str,
    *,
    settings: Settings | None = None,
) -> int:
    """Hydrate lightweight fundamental quality & hard-risk screening snapshot into `stock_fundamental_risk`."""
    if getattr(db, "read_only", False) or not as_of_date:
        return 0
    cfg = settings or get_settings()
    d_obj = date.fromisoformat(as_of_date)

    records: dict[str, dict[str, Any]] = {}

    def _slot(sym: str) -> dict[str, Any]:
        return records.setdefault(
            sym,
            {
                "report_period": "",
                "roe_pct": None,
                "rev_yoy_pct": None,
                "net_profit_yoy_pct": None,
                "forecast_type": "",
                "forecast_profit_min_pct": None,
                "forecast_profit_max_pct": None,
                "next_disclosure_date": None,
                "holder_num": None,
                "holder_num_chg_pct": None,
                "is_st_official": False,
                "is_suspended": False,
                "risk_tags": [],
            },
        )

    if adapter is not None:
        st_rows, _ = _safe_adapter_call(cfg, "st", lambda: adapter.fetch_st_stocks(as_of_date))
        for r in st_rows:
            sym = normalize_symbol(str(r.get("symbol") or r.get("ts_code") or r.get("code") or ""))
            if sym:
                s = _slot(sym)
                s["is_st_official"] = True
                if "官方ST风险" not in s["risk_tags"]:
                    s["risk_tags"].append("官方ST风险")

        susp_rows, _ = _safe_adapter_call(cfg, "suspend", lambda: adapter.fetch_suspended_stocks(as_of_date))
        for r in susp_rows:
            sym = normalize_symbol(str(r.get("symbol") or r.get("ts_code") or r.get("code") or ""))
            if sym:
                s = _slot(sym)
                s["is_suspended"] = True
                if "停牌" not in s["risk_tags"]:
                    s["risk_tags"].append("停牌")

        fi_rows, _ = _safe_adapter_call(cfg, "finance_indicator", lambda: adapter.fetch_finance_indicator_batch(as_of_date))
        for sym, r in _snapshot_rows(fi_rows).items():
            s = _slot(sym)
            s["report_period"] = _report_period(r)
            for field, keys in (
                ("roe_pct", ("equity_roe", "net_roe", "du_return_on_equity", "roe")),
                ("rev_yoy_pct", ("inc_revenue_rate", "or_yoy", "rev_yoy")),
                ("net_profit_yoy_pct", ("inc_net_profit_rate", "netprofit_yoy", "net_profit_yoy")),
            ):
                value = observed(*(r.get(key) for key in keys))
                if value is not None:
                    s[field] = round(value, 2)

        fc_rows, _ = _safe_adapter_call(cfg, "finance_forecast", lambda: adapter.fetch_finance_forecast_batch(as_of_date))
        for r in fc_rows:
            sym = normalize_symbol(str(r.get("symbol") or r.get("ts_code") or r.get("code") or ""))
            if not sym:
                continue
            s = _slot(sym)
            s["report_period"] = s["report_period"] or _report_period(r)
            ftype = str(r.get("type") or r.get("forecast_type") or "").strip()[:32]
            s["forecast_type"] = ftype
            if r.get("p_change_min") is not None:
                s["forecast_profit_min_pct"] = round(safe_float(r.get("p_change_min"), 0.0), 2)
            if r.get("p_change_max") is not None:
                s["forecast_profit_max_pct"] = round(safe_float(r.get("p_change_max"), 0.0), 2)
            p_min = s["forecast_profit_min_pct"]
            if any(tok in ftype for tok in _NEGATIVE_FORECAST_TOKENS) or (p_min is not None and p_min <= -50.0):
                tag = f"业绩预警({ftype or f'{p_min:.0f}%'})"
                if tag not in s["risk_tags"]:
                    s["risk_tags"].append(tag)

        disc_rows, _ = _safe_adapter_call(cfg, "finance_disclosure_date", lambda: adapter.fetch_finance_disclosure_batch(as_of_date))
        revisions: dict[str, float] = {}
        for r in disc_rows:
            sym = normalize_symbol(str(r.get("symbol") or r.get("ts_code") or r.get("code") or ""))
            dd = _to_iso_date(r.get("actual_date") or r.get("pre_date") or r.get("disclosure_date"))
            if not sym or not dd:
                continue
            revision = observed(r.get("revision_no"))
            if sym in revisions and (revision is None or revision < revisions[sym]):
                continue
            if revision is not None:
                revisions[sym] = revision
            s = _slot(sym)
            s["report_period"] = s["report_period"] or _report_period(r)
            s["next_disclosure_date"] = date.fromisoformat(dd)

        hd_rows, _ = _safe_adapter_call(cfg, "finance_holder_number", lambda: adapter.fetch_finance_holder_number_batch(as_of_date))
        for sym, r in _snapshot_rows(hd_rows).items():
            s = _slot(sym)
            s["report_period"] = s["report_period"] or _report_period(r)
            hn = int(safe_float(r.get("shareholder") or r.get("holder_num") or r.get("holders"), 0))
            if hn > 0:
                s["holder_num"] = hn
            chg = r.get("holder_num_chg_pct") if r.get("holder_num_chg_pct") is not None else r.get("chg_pct")
            if chg is not None:
                s["holder_num_chg_pct"] = round(safe_float(chg, 0.0), 2)

    # Separate OLTP query for recent CNINFO major-risk announcements (zero hybrid SQL)
    try:
        since_d = (d_obj - timedelta(days=14)).isoformat()
        ann_rows = db.fetchall_dicts(
            """
            SELECT title, symbols_json
            FROM intel_raw_items
            WHERE category = 'ANNOUNCEMENT' AND trade_date >= ?
            ORDER BY trade_date DESC
            LIMIT 300
            """,
            [since_d],
        )
        for ar in ann_rows:
            title = str(ar.get("title") or "")
            hit = next((tok for tok in _CNINFO_MAJOR_RISK_TOKENS if tok in title), None)
            if not hit:
                continue
            try:
                syms = json.loads(str(ar.get("symbols_json") or "[]"))
            except Exception:
                syms = []
            for raw_sym in syms:
                sym = normalize_symbol(str(raw_sym or ""))
                if sym:
                    s = _slot(sym)
                    tag = f"公告风险({hit})"
                    if tag not in s["risk_tags"]:
                        s["risk_tags"].append(tag)
    except Exception:
        pass

    if not records:
        return 0
    batch = []
    for sym, s in records.items():
        major_flag = bool(s["is_st_official"] or s["is_suspended"] or s["risk_tags"])
        batch.append(
            (
                d_obj,
                sym,
                s["report_period"],
                s["roe_pct"],
                s["rev_yoy_pct"],
                s["net_profit_yoy_pct"],
                s["forecast_type"],
                s["forecast_profit_min_pct"],
                s["forecast_profit_max_pct"],
                s["next_disclosure_date"],
                s["holder_num"],
                s["holder_num_chg_pct"],
                bool(s["is_st_official"]),
                bool(s["is_suspended"]),
                major_flag,
                json.dumps(s["risk_tags"][:6], ensure_ascii=False),
            )
        )
    db.executemany(
        """
        INSERT OR REPLACE INTO stock_fundamental_risk
        (as_of_date, symbol, report_period, roe_pct, rev_yoy_pct, net_profit_yoy_pct,
         forecast_type, forecast_profit_min_pct, forecast_profit_max_pct, next_disclosure_date,
         holder_num, holder_num_chg_pct, is_st_official, is_suspended, major_risk_flag, risk_tags_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        batch,
    )
    return len(batch)


def hydrate_sector_member_map(
    db: DuckDBClient,
    trade_date: str,
    *,
    adapter: MeoZAdapter | None = None,
    settings: Settings | None = None,
) -> int:
    """Build unified 3-level `sector_member_map` (SUPER / INDUSTRY / CONCEPT) for `trade_date`."""
    if getattr(db, "read_only", False) or not trade_date:
        return 0
    cfg = settings or get_settings()
    d_obj = date.fromisoformat(trade_date)
    rows_by_key: dict[tuple[str, str, str], tuple[Any, ...]] = {}

    def _put(level: str, code: str, name: str, parent_id: str, sym: str, source: str) -> None:
        if not code or not sym:
            return
        rows_by_key[(level, code, sym)] = (d_obj, level, code[:64], name[:128], parent_id[:32], sym[:16], source[:24])

    # Backfills cannot use the current industry to label an earlier session.
    directory = industries_at(db, trade_date)
    short_to_full = {sym.split(".")[0]: sym for sym in directory}
    for sym, ind in directory.items():
        sup = resolve_super_sector_for_industry(ind)
        parent_id = sup[0] if sup else ""
        _put("INDUSTRY", f"IND:{ind}", ind, parent_id, sym, "directory")
        if sup:
            _put("SUPER", sup[0], sup[1], sup[0], sym, "directory_rollup")

    tf_name_by_code = {
        str(r["theme_code"]): str(r.get("theme_name") or r["theme_code"])
        for r in db.fetchall_dicts("SELECT theme_code, theme_name FROM theme_daily_flow WHERE trade_date = ?", [trade_date])
    }
    mem_rows = db.fetchall_dicts("SELECT theme_symbol, symbols_json FROM theme_members_cache WHERE trade_date = ?", [trade_date])
    for mr in mem_rows:
        tcode = str(mr["theme_symbol"]).strip()
        tname = tf_name_by_code.get(tcode, tcode)
        sup = resolve_super_sector_for_theme_name(tname)
        parent_id = sup[0] if sup else ""
        try:
            syms = json.loads(str(mr.get("symbols_json") or "[]"))
        except Exception:
            syms = []
        for raw_s in syms:
            s_short = str(raw_s).upper().split(".")[0]
            full_s = short_to_full.get(s_short) or normalize_symbol(str(raw_s))
            if full_s:
                _put("CONCEPT", tcode, tname, parent_id, full_s, "jx")
                if sup and ("SUPER", sup[0], full_s) not in rows_by_key:
                    _put("SUPER", sup[0], sup[1], sup[0], full_s, "jx_concept")

    kpl_rows = db.fetchall_dicts(
        "SELECT UPPER(symbol) AS symbol, theme_code, theme_name FROM theme_kpl_members WHERE trade_date = ?",
        [trade_date],
    )
    for kr in kpl_rows:
        tcode = str(kr["theme_code"]).strip()
        tname = str(kr.get("theme_name") or tcode).strip()
        sym = str(kr["symbol"]).upper()
        sup = resolve_super_sector_for_theme_name(tname)
        parent_id = sup[0] if sup else ""
        _put("CONCEPT", f"KPL:{tcode}", tname, parent_id, sym, "kpl")
        if sup and ("SUPER", sup[0], sym) not in rows_by_key:
            _put("SUPER", sup[0], sup[1], sup[0], sym, "kpl_concept")

    if adapter is not None:
        ind_rows, _ = _safe_adapter_call(cfg, "theme_industry", lambda: adapter.fetch_theme_industry(trade_date))
        for ir in ind_rows:
            tcode = str(ir.get("theme_code") or ir.get("code") or ir.get("industry_code") or "").strip()
            tname = str(ir.get("theme_name") or ir.get("name") or ir.get("industry_name") or tcode).strip()
            raw_syms = ir.get("symbols") or ir.get("stocks") or []
            if not tcode or not isinstance(raw_syms, list):
                continue
            sup = resolve_super_sector_for_industry(tname)
            parent_id = sup[0] if sup else ""
            for item in raw_syms:
                raw_s = item.get("symbol") if isinstance(item, dict) else item
                full_s = normalize_symbol(str(raw_s or ""))
                if full_s:
                    _put("INDUSTRY", tcode, tname, parent_id, full_s, "meoz_ind")
                    if sup:
                        _put("SUPER", sup[0], sup[1], sup[0], full_s, "meoz_ind")

    if not rows_by_key:
        return 0
    db.executemany(
        """
        INSERT OR REPLACE INTO sector_member_map
        (trade_date, level, sector_code, sector_name, parent_sector_id, symbol, source)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        list(rows_by_key.values()),
    )
    return len(rows_by_key)
