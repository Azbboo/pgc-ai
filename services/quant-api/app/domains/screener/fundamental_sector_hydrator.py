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
from app.connectors.finance_history import (
    compact_date,
    disclosures,
    publication,
    published_rows,
    report_period,
    symbol_of,
)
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


_SOURCE_FIELDS = {
    "st": ("is_st_official",),
    "suspend": ("is_suspended",),
    "finance_indicator": ("report_period", "roe_pct", "rev_yoy_pct", "net_profit_yoy_pct"),
    "finance_forecast": ("forecast_type", "forecast_profit_min_pct", "forecast_profit_max_pct"),
    "finance_disclosure_date": ("next_disclosure_date",),
    "finance_holder_number": ("holder_num", "holder_num_chg_pct"),
}
_TAG_SOURCE = {"官方ST风险": "st", "停牌": "suspend", "业绩预警": "finance_forecast", "公告风险": "announcements"}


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

    cutoff = compact_date(as_of_date)
    ok: dict[str, bool] = {}
    indicators: dict[str, dict[str, Any]] = {}
    missing_evidence: set[str] = set()
    coverage: dict[str, set[str]] = {}
    if adapter is not None:
        st_rows, ok["st"] = _safe_adapter_call(cfg, "st", lambda: adapter.fetch_st_stocks(as_of_date))
        for r in st_rows:
            sym = normalize_symbol(str(r.get("symbol") or r.get("ts_code") or r.get("code") or ""))
            if sym:
                s = _slot(sym)
                s["is_st_official"] = True
                if "官方ST风险" not in s["risk_tags"]:
                    s["risk_tags"].append("官方ST风险")

        susp_rows, ok["suspend"] = _safe_adapter_call(cfg, "suspend", lambda: adapter.fetch_suspended_stocks(as_of_date))
        for r in susp_rows:
            sym = normalize_symbol(str(r.get("symbol") or r.get("ts_code") or r.get("code") or ""))
            if sym:
                s = _slot(sym)
                s["is_suspended"] = True
                if "停牌" not in s["risk_tags"]:
                    s["risk_tags"].append("停牌")

        disc_rows, ok["finance_disclosure_date"] = _safe_adapter_call(
            cfg, "finance_disclosure_date", lambda: adapter.fetch_finance_disclosure_batch(as_of_date)
        )
        evidence = disclosures(disc_rows, cutoff)
        fi_rows, ok["finance_indicator"] = _safe_adapter_call(cfg, "finance_indicator", lambda: adapter.fetch_finance_indicator_batch(as_of_date))
        coverage["finance_indicator"] = {symbol_of(row) for row in fi_rows}
        indicators = published_rows(fi_rows, cutoff, evidence)
        if not ok["finance_disclosure_date"]:
            missing_evidence = {symbol_of(row) for row in fi_rows if not publication(row)}
        for sym, r in indicators.items():
            s = _slot(sym)
            s["report_period"] = report_period(r)
            for field, keys in (
                ("roe_pct", ("equity_roe", "net_roe", "du_return_on_equity", "roe")),
                ("rev_yoy_pct", ("inc_revenue_rate", "or_yoy", "rev_yoy")),
                ("net_profit_yoy_pct", ("inc_net_profit_rate", "netprofit_yoy", "net_profit_yoy")),
            ):
                value = observed(*(r.get(key) for key in keys))
                if value is not None:
                    s[field] = round(value, 2)

        fc_rows, ok["finance_forecast"] = _safe_adapter_call(cfg, "finance_forecast", lambda: adapter.fetch_finance_forecast_batch(as_of_date))
        for sym, r in published_rows(fc_rows, cutoff).items():
            s = _slot(sym)
            s["report_period"] = s["report_period"] or report_period(r)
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

        for (sym, _period), r in sorted(evidence.items()):
            dd = compact_date(r.get("actual_date") or r.get("pre_date") or r.get("disclosure_date"))
            if not dd:
                continue
            s = _slot(sym)
            s["report_period"] = s["report_period"] or report_period(r)
            s["next_disclosure_date"] = date.fromisoformat(dd)

        hd_rows, ok["finance_holder_number"] = _safe_adapter_call(cfg, "finance_holder_number", lambda: adapter.fetch_finance_holder_number_batch(as_of_date))
        coverage["finance_holder_number"] = {symbol_of(row) for row in hd_rows}
        for sym, r in published_rows(hd_rows, cutoff).items():
            s = _slot(sym)
            s["report_period"] = s["report_period"] or report_period(r)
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
            WHERE category = 'ANNOUNCEMENT' AND trade_date BETWEEN ? AND ?
            ORDER BY trade_date DESC
            LIMIT 300
            """,
            [since_d, d_obj],
        )
        ok["announcements"] = True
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

    # A failed sub-feed cannot revoke values verified in a prior refresh of the same date.
    if adapter is not None or records:
        for old in db.fetchall_dicts("SELECT * FROM stock_fundamental_risk WHERE as_of_date=?", [d_obj]):
            sym = old["symbol"]
            if sym not in records and not any(ok.get(src) for src in _SOURCE_FIELDS):
                continue
            slot = _slot(sym)
            for source, fields in _SOURCE_FIELDS.items():
                # Absence removes an ST/suspension flag. A missing company in a financial
                # snapshot cannot replace a prior verified row with null metrics.
                absent = source in coverage and sym not in coverage[source]
                if not ok.get(source) or absent or (
                    source == "finance_indicator" and sym in missing_evidence
                    and (sym not in indicators or (old["report_period"] or "") > report_period(indicators[sym]))
                ):
                    slot.update({key: old[key] for key in fields})
            try:
                tags = json.loads(old.get("risk_tags_json") or "[]")
            except (TypeError, ValueError):
                tags = []
            for tag in tags:
                source = next((src for prefix, src in _TAG_SOURCE.items() if tag.startswith(prefix)), "")
                if not ok.get(source) and tag not in slot["risk_tags"]:
                    slot["risk_tags"].append(tag)
            if old["major_risk_flag"] and not tags and not (old["is_st_official"] or old["is_suspended"]):
                slot["unattributed_risk"] = True
    if not records:
        return 0
    batch = []
    for sym, s in records.items():
        major_flag = bool(s["is_st_official"] or s["is_suspended"] or s["risk_tags"] or s.get("unattributed_risk"))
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
