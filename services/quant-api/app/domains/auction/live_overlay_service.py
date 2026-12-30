"""Call-Auction Live Post-Auction Quote Overlay, 5d Sparklines & Sector Reverse-Filter Leads."""

from __future__ import annotations

from datetime import date, time
from hashlib import sha256
from typing import Any

from app.config import Settings
from app.connectors.meoz_adapter import MeoZError, get_meoz_adapter
from app.domains.auction.sector_members_helper import load_theme_members_for_date
from app.domains.market.sessions import closed_through
from app.engines.call_auction import (
    enrich_sector_strength_100,
    evaluate_seal_state,
    fallback_strength_from_legacy_score,
    is_20cm_symbol,
)
from app.infra.redis_client import get_redis_runtime
from app.storage.duckdb_client import DuckDBClient
from app.utils.auction_observations import session_symbol, value_of
from app.utils.math_safe import safe_float, safe_pct_change

from .scorer_version import short_key
from .time_rules import before, now_cn, opening_limit, session_day

_PRE_OPEN_PHASES = {"PRE_0915", "CANCELABLE_0915_0920", "PREVIEW_0920_0925"}


def _fetch_fresh_intraday_quotes(
    cfg: Settings,
    td: str,
    symbols: list[str],
) -> dict[str, dict[str, Any]]:
    """Batch-fetch fresh intraday quotes from MeoZ `daily` with 25s Redis single-flight cache."""
    if not symbols or not cfg.has_meoz_api_key():
        return {}
    clean_syms = sorted({s.upper() for s in symbols if s})[:45]
    codes = [s.split(".")[0] for s in clean_syms]
    if not codes:
        return {}
    digest=sha256(",".join(clean_syms).encode()).hexdigest()
    cache_key=short_key("liveq", td)+f":{digest}"
    rt = get_redis_runtime(cfg)

    def _load() -> dict[str, dict[str, Any]]:
        ad = get_meoz_adapter(cfg)
        try:
            rows = ad.query(
                "daily",
                params={"tradedate": td.replace("-", ""), "symbols": ",".join(codes)},
                task_id="auc-live-q",
            )
        except MeoZError:
            return {}
        finally:
            ad.close()
        out: dict[str, dict[str, Any]] = {}
        for r in rows:
            sym=session_symbol(r,td)
            close=value_of(r.get("close"))
            if sym not in clean_syms or not close or close<=0:
                continue
            pct=value_of(r.get("pct_chg"))
            base=value_of(r.get("prev_close") or r.get("pre_close"))
            if pct is None and base and base>0:
                pct=safe_pct_change(close,base)
            out[sym]={"close":close, "high":value_of(r.get("high")), "low":value_of(r.get("low")),
                      "pct_chg":pct,"quote_time":"当日记录"}
        return out

    res = rt.single_flight(
        cache_key,
        _load,
        ttl_seconds=25.0,
        cache_predicate=lambda v: isinstance(v, dict) and len(v) > 0,
    )
    return res if isinstance(res, dict) else {}


def _load_5d_sparklines(
    db: DuckDBClient,
    td: str,
    symbols: list[str],
) -> dict[str, list[dict[str, Any]]]:
    """Load last 5 trading days of 09:25 auction & post-auction gain per symbol (ascending)."""
    syms = sorted({s.upper() for s in symbols if s})
    if not syms:
        return {}
    clock=now_cn()
    td=min(td,opening_limit(clock).isoformat())
    date_rows = db.fetchall_dicts(
        "SELECT DISTINCT CAST(trade_date AS VARCHAR) AS td FROM daily_auction WHERE trade_date <= ? AND m_price>0 AND auc_amt>0 AND auc_vol>0 ORDER BY trade_date DESC LIMIT 5",
        [td],
    )
    dates_asc = sorted(str(r["td"])[:10] for r in date_rows if r.get("td"))
    if not dates_asc:
        return {}
    ph_sym = ",".join("?" for _ in syms)
    auc_rows = db.fetchall_dicts(
        f"""
        SELECT CAST(trade_date AS VARCHAR) AS td, UPPER(symbol) AS symbol, m_price, auc_pct_chg
        FROM daily_auction
        WHERE trade_date >= ? AND trade_date <= ? AND UPPER(symbol) IN ({ph_sym})
        AND m_price>0 AND auc_pct_chg IS NOT NULL AND auc_amt>0 AND auc_vol>0 ORDER BY trade_date ASC
        """,
        [dates_asc[0], dates_asc[-1], *syms],
    )
    snap_rows = db.fetchall_dicts(
        f"""
        SELECT CAST(trade_date AS VARCHAR) AS td, UPPER(symbol) AS symbol, close
        FROM screener_daily_snapshot
        WHERE trade_date >= ? AND trade_date <= ? AND UPPER(symbol) IN ({ph_sym})
        """,
        [dates_asc[0], min(dates_asc[-1],closed_through(clock).isoformat()), *syms],
    )
    close_map = {(str(r["td"])[:10], str(r["symbol"]).upper()): safe_float(r.get("close"), 0.0) for r in snap_rows}

    out: dict[str, list[dict[str, Any]]] = {}
    for r in auc_rows:
        d = str(r["td"])[:10]
        s = str(r["symbol"]).upper()
        mp = safe_float(r.get("m_price"), 0.0)
        cp = close_map.get((d, s), 0.0)
        after_pct = round(safe_pct_change(cp, mp), 2) if (cp > 0 and mp > 0) else None
        out.setdefault(s, []).append(
            {
                "td": d[5:],
                "auc_pct": round(safe_float(r.get("auc_pct_chg"), 0.0), 2),
                "after_auc_pct": after_pct,
            }
        )
    return out


def _apply_sector_filter_and_supplement(
    db: DuckDBClient,
    td: str,
    working_cands: list[dict[str, Any]],
    sectors: list[dict[str, Any]],
    theme_to_syms: dict[str, set[str]],
    name_to_code: dict[str, str],
    sector_filter: str,
) -> list[dict[str, Any]]:
    sf = sector_filter.strip()
    target_code = sf if sf in theme_to_syms else name_to_code.get(sf, "")
    matched_sec = next(
        (s for s in sectors if s.get("theme_code") == target_code or s.get("theme_name") == sf),
        None,
    )
    target_name = str(matched_sec.get("theme_name") or sf) if matched_sec else sf
    target_score = int(matched_sec.get("sector_score") or 12) if matched_sec else 12
    member_syms = theme_to_syms.get(target_code, set())

    kept = [
        c
        for c in working_cands
        if (member_syms and str(c.get("symbol") or "").upper() in member_syms)
        or str(c.get("sector_name") or "") == target_name
    ]
    existing_syms = {str(c.get("symbol") or "").upper() for c in kept}
    if not member_syms:
        return kept

    ph = ",".join("?" for _ in member_syms)
    sup_rows = db.fetchall_dicts(
        f"""
        SELECT UPPER(symbol) AS symbol, name, m_price, auc_pct_chg, auc_amt,
               auc_vol_ratio, auc_to_pre_vol_pct, auc_net
        FROM daily_auction
        WHERE trade_date = ? AND UPPER(symbol) IN ({ph}) AND m_price>0 AND auc_amt>0 AND auc_vol>0 AND auc_pct_chg IS NOT NULL
        ORDER BY auc_pct_chg DESC, auc_amt DESC
        LIMIT 25
        """,
        [td, *sorted(member_syms)],
    )
    if not sup_rows:
        return kept
    fd_rows = db.fetchall_dicts(
        "SELECT UPPER(symbol) AS symbol, ztwme_0920, ztwme_0925, seal_state FROM daily_auction_fd_frames WHERE trade_date = ?",
        [td],
    )
    fd_lookup = {str(r["symbol"]).upper(): r for r in fd_rows}
    added = 0
    for rank_i, sr in enumerate(sup_rows, start=1):
        sym = str(sr["symbol"]).upper()
        nm = str(sr.get("name") or sym)
        if sym in existing_syms or "ST" in nm.upper() or "退" in nm:
            continue
        fd = fd_lookup.get(sym, {})
        seal_st = str(fd.get("seal_state") or "none")
        if seal_st == "none" and (safe_float(fd.get("ztwme_0920")) > 0 or safe_float(fd.get("ztwme_0925")) > 0):
            seal_st = evaluate_seal_state(safe_float(fd.get("ztwme_0920")), safe_float(fd.get("ztwme_0925")))[0]
        kept.append(
            {
                "symbol": sym,
                "code": sym.split(".")[0],
                "name": nm[:32],
                "strategy_tags": [],
                "strategy_labels": ["板块领涨补充"],
                "hunter_score": 0.0,
                "hunter_grade": "B",
                "sector_name": target_name,
                "sector_score": target_score,
                "peer_rank": rank_i,
                "seal_state": seal_st,
                "chg_risk_flag": safe_float(sr.get("auc_pct_chg"), 0.0) >= (16.0 if is_20cm_symbol(sym) else 8.0),
                "gate_passed": True,
                "veto_reasons": [],
                "dual_ai_prob": 0.0,
                "dual_ai_raw": 0.0,
                "pro_score": 0.0,
                "k3_risk": 0.0,
                "dual_veto": False,
                "verdict_tier": "WATCH",
                "engine_mode": "板块竞价领涨",
                "m_price": round(safe_float(sr.get("m_price"), 0.0), 2),
                "auc_pct_chg": round(safe_float(sr.get("auc_pct_chg"), 0.0), 2),
                "auc_amt_yi": round(safe_float(sr.get("auc_amt"), 0.0) / 1e8, 3),
                "auc_vol_ratio": round(safe_float(sr.get("auc_vol_ratio"), 0.0), 2),
                "auc_to_pre_vol_pct": round(safe_float(sr.get("auc_to_pre_vol_pct"), 0.0), 2),
                "auc_net_wan": round(safe_float(sr.get("auc_net"), 0.0) / 1e4, 1),
                "brief": {},
                "is_sector_supplement": True,
            }
        )
        existing_syms.add(sym)
        added += 1
        if added >= 10:
            break
    return kept


def enrich_live_intraday_overlay(
    db: DuckDBClient,
    cfg: Settings,
    td: str,
    *,
    candidates: list[dict[str, Any]],
    sectors: list[dict[str, Any]],
    bellwethers: list[dict[str, Any]],
    is_live_today: bool,
    phase: str,
    sector_filter: str | None = None,
    matched_auctions_override: dict[str, float] | None = None,
    theme_members_override: list[dict[str, str]] | None = None,
    frozen_members: bool = False,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Attach live/close quotes, relative post-auction gains, 5d sparklines & sector-click top-10 leads."""
    now=now_cn()
    selected=date.fromisoformat(td)
    preview=phase in _PRE_OPEN_PHASES
    pre_open=(is_live_today and preview) or selected>now.date() or (selected==now.date() and now.time()<time(9,30))
    closed=selected<=closed_through(now)
    quote_status="PRE_OPEN" if pre_open else ("CLOSED" if closed else "SNAPSHOT")
    members = (theme_members_override or []) if frozen_members else load_theme_members_for_date(db, td)
    if is_live_today and theme_members_override and not frozen_members:
        covered = {m["theme_code"] for m in theme_members_override}
        members = [*theme_members_override, *(m for m in members if m["theme_code"] not in covered)]
    theme_to_syms: dict[str, set[str]] = {}
    sym_to_themes: dict[str, set[str]] = {}
    name_to_code: dict[str, str] = {}
    for m in members:
        tc, tn, sym = m["theme_code"], m["theme_name"], m["symbol"]
        theme_to_syms.setdefault(tc, set()).add(sym)
        sym_to_themes.setdefault(sym, set()).add(tc)
        if tn and tn not in name_to_code:
            name_to_code[tn] = tc

    # Count per-theme strategy candidates & locked-limit bellwethers before sector filtering
    cand_cnt_by_code: dict[str, int] = {}
    cand_cnt_by_name: dict[str, int] = {}
    for c in candidates:
        csym = str(c.get("symbol") or "").upper()
        cname = str(c.get("sector_name") or "").strip()
        matched_codes = set(sym_to_themes.get(csym, ()))
        if cname and cname in name_to_code:
            matched_codes.add(name_to_code[cname])
        for tc in matched_codes:
            cand_cnt_by_code[tc] = cand_cnt_by_code.get(tc, 0) + 1
        if cname:
            cand_cnt_by_name[cname] = cand_cnt_by_name.get(cname, 0) + 1

    bell_cnt_by_key: dict[str, int] = {}
    for b in bellwethers:
        bsym = str(b.get("symbol") or "").upper()
        bname = str(b.get("sector_name") or "").strip()
        matched_codes = set(sym_to_themes.get(bsym, ()))
        if bname and bname in name_to_code:
            matched_codes.add(name_to_code[bname])
        for tc in matched_codes:
            bell_cnt_by_key[tc] = bell_cnt_by_key.get(tc, 0) + 1
        if bname:
            bell_cnt_by_key[bname] = bell_cnt_by_key.get(bname, 0) + 1

    working_cands = [dict(c, is_sector_supplement=bool(c.get("is_sector_supplement", False))) for c in candidates]
    if sector_filter and sector_filter.strip() and not preview:
        working_cands = _apply_sector_filter_and_supplement(
            db, td, working_cands, sectors, theme_to_syms, name_to_code, sector_filter
        )
    elif sector_filter and preview:
        selected_code=name_to_code.get(sector_filter,sector_filter)
        working_cands=[c for c in working_cands if c.get("symbol") in theme_to_syms.get(selected_code,set()) or c.get("sector_name")==sector_filter]

    snap_map: dict[str, dict[str, Any]] = {}
    if not pre_open and closed:
        for r in db.fetchall_dicts(
            "SELECT UPPER(symbol) AS symbol, open, high, low, close, pct_chg FROM screener_daily_snapshot WHERE trade_date=? AND close>0",
            [td],
        ):
            snap_map[str(r["symbol"]).upper()] = {k:value_of(r.get(k)) for k in ("close","high","low","pct_chg")}
    elif not pre_open and is_live_today and selected==now.date() and session_day(selected):
        targets = [str(x["symbol"]).upper() for x in (working_cands + bellwethers) if x.get("symbol")]
        snap_map.update(_fetch_fresh_intraday_quotes(cfg, td, targets))

    matched_auctions = matched_auctions_override or {}
    if snap_map and not matched_auctions:
        matched_auctions = {r["symbol"]:value_of(r["auc_pct_chg"]) for r in db.fetchall_dicts(
            """SELECT symbol,auc_pct_chg FROM daily_auction
            WHERE trade_date=? AND m_price>0 AND auc_amt>0 AND auc_vol>0 AND auc_pct_chg IS NOT NULL""",[td]
        )}

    all_disp_syms = [str(x["symbol"]).upper() for x in (working_cands + bellwethers) if x.get("symbol")]
    spark_map = _load_5d_sparklines(db, before(td) if preview else td, all_disp_syms)

    out_sectors_raw: list[dict[str, Any]] = []
    for sec in sectors:
        s_copy = dict(sec)
        tcode = str(s_copy.get("theme_code") or "")
        tname = str(s_copy.get("theme_name") or "")
        syms = theme_to_syms.get(tcode, set())
        paired=[(snap_map[s]["pct_chg"],matched_auctions[s],s) for s in syms if s in snap_map
            and snap_map[s]["pct_chg"] is not None and matched_auctions.get(s) is not None]
        s_copy["paired_count"]=len(paired)
        s_copy["avg_live_chg"]=round(sum(x for x,_,_ in paired)/len(paired),2) if paired else None
        s_copy["after_auc_premium"]=round(sum(x-y for x,y,_ in paired)/len(paired),2) if paired else None
        s_copy["live_strong_cnt"]=sum(x >= (10 if is_20cm_symbol(s) else 5) for x,_,s in paired)
        s_copy.setdefault("is_burst_anomaly", False)
        s_copy.setdefault("burst_ratio", 0.0)
        s_copy["candidate_cnt"] = int(cand_cnt_by_code.get(tcode, cand_cnt_by_name.get(tname, 0)))
        out_sectors_raw.append(s_copy)

    out_sectors = enrich_sector_strength_100(
        out_sectors_raw,
        bellwether_counts=bell_cnt_by_key,
        sort_output=True,
    )
    sec_strength_by_name: dict[str, tuple[int, str]] = {}
    for sec in out_sectors:
        tn = str(sec.get("theme_name") or "").strip()
        if tn and tn not in sec_strength_by_name:
            sec_strength_by_name[tn] = (
                int(sec.get("strength_score") or 50),
                str(sec.get("strength_grade") or "B"),
            )

    def _decorate(item: dict[str, Any]) -> dict[str, Any]:
        sym = str(item.get("symbol") or "").upper()
        mp = safe_float(item.get("m_price"), 0.0)
        q = snap_map.get(sym) if not pre_open else None
        cp = safe_float(q.get("close"), 0.0) if q else 0.0
        hp = safe_float(q.get("high"), 0.0) if q else 0.0
        lp = safe_float(q.get("low"), 0.0) if q else 0.0
        pct = value_of(q.get("pct_chg")) if q else None
        sec_nm = str(item.get("sector_name") or "").strip()
        if sec_nm in sec_strength_by_name:
            s100, sgrade = sec_strength_by_name[sec_nm]
        else:
            s100, sgrade, _slbl = fallback_strength_from_legacy_score(int(item.get("sector_score") or 10))
        return {
            **item,
            "sector_strength_score": s100,
            "sector_strength_grade": sgrade,
            "cur_price": round(cp, 2) if cp > 0 else None,
            "cur_pct_chg": round(pct,2) if pct is not None and cp>0 else None,
            "after_auc_pct": round(safe_pct_change(cp, mp), 2) if (cp > 0 and mp > 0) else None,
            "high_from_auc_pct": round(safe_pct_change(hp, mp), 2) if (hp > 0 and mp > 0) else None,
            "low_from_auc_pct": round(safe_pct_change(lp, mp), 2) if (lp > 0 and mp > 0) else None,
            "t1_close_pct": None,
            "quote_time": q.get("quote_time") if q else None,
            "quote_status": quote_status,
            "spark_5d": spark_map.get(sym, []),
        }

    out_cands = [_decorate(c) for c in working_cands]
    out_bells = [_decorate(b) for b in bellwethers]

    return out_cands, out_sectors, out_bells
