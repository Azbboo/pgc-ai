"""Collect the requested auction only. Never fall back to a pre-loaded close during preview."""
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar
from datetime import date
from typing import Any

from app.config import Settings
from app.connectors.meoz_adapter import MeoZError, get_meoz_adapter
from app.engines.call_auction.v6_micro import seal_frames
from app.storage.duckdb_client import DuckDBClient
from app.utils.auction_observations import has_match, session_matches, session_symbol
from app.utils.market_symbols import normalize_symbol
from app.utils.math_safe import safe_float

from .auction_writes import write_slice
from .sector_members_helper import load_theme_members_for_date, parse_fd_seal_amounts
from .time_rules import in_commit_window, in_freeze_window, now_cn, opening_limit, prior_session

freeze_start = ContextVar("auction_start", default=None)
_LAST_INPUT_META: ContextVar[dict[str, Any] | None] = ContextVar("pgc_auction_input_meta", default=None)


def reset_last_input_meta() -> None:
    _LAST_INPUT_META.set(None)


def get_last_input_meta() -> dict[str, Any] | None:
    return _LAST_INPUT_META.get()


def _fetch_live_auction_inputs(
    db: DuckDBClient,
    cfg: Settings,
    td: str,
    *,
    persist_olap: bool,
    fetch_remote: bool = True,
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    now = now_cn()
    preview = date.fromisoformat(td) > opening_limit(now)
    require_remote = persist_olap and fetch_remote and in_freeze_window(td, freeze_start.get() or now)
    auc_rows = []
    fresh_matches = False
    observed_at = now
    raw_rows, frames_v6, venues = {}, {}, {}
    ambiguous = set()
    fd_rows = [] if preview else db.fetchall_dicts("SELECT * FROM daily_auction_fd_frames WHERE trade_date = ?", [td])
    fd_map: dict[str, dict[str, Any]] = {str(r["symbol"]).upper(): dict(r) for r in fd_rows}
    prev_td = prior_session(td)
    kpl_members = load_theme_members_for_date(db, prev_td) if prev_td else []
    live_fallback_members: list[dict[str, Any]] = []
    burst_themes: list[dict[str, Any]] = []

    if fetch_remote and cfg.has_meoz_api_key():
        ad = get_meoz_adapter(cfg)
        try:
            remote_auc = ad.fetch_daily_auc(td, task_id=f"mtx-auc-{td}")
            observed_at = now_cn()
            # The four independent books share the adapter's connection pool. Join before
            # merging them so completion order cannot change the sector or seal evidence.
            with ThreadPoolExecutor(max_workers=4, thread_name_prefix="auction-books") as pool:
                if remote_auc:
                    kp = pool.submit(ad.fetch_auc_kp, td, force_history=False, task_id=f"mtx-kp-{td}")
                    down = pool.submit(ad.fetch_auc_kp_down, td, task_id=f"mtx-dn-{td}")
                frames = pool.submit(ad.fetch_daily_auc_fd, td, task_id=f"mtx-fd-{td}")
                themes = pool.submit(ad.fetch_theme_auc_kp, td, task_id=f"mtx-th-{td}")
            if remote_auc:
                kp_map: dict[str, dict[str, Any]] = {}
                try:
                    for kr in kp.result():
                        s = session_symbol(kr,td)
                        if s:
                            kp_map[s] = kr
                            kp_s20, kp_s25 = parse_fd_seal_amounts(kr)
                            if kp_s20 > 0 or kp_s25 > 0:
                                entry = fd_map.setdefault(s, {"symbol": s, "ztwme_0920": 0.0, "ztwme_0925": 0.0})
                                if kp_s20 > 0 and safe_float(entry.get("ztwme_0920"), 0.0) <= 0:
                                    entry["ztwme_0920"] = kp_s20
                                if kp_s25 > 0:
                                    entry["ztwme_0925"] = kp_s25
                            raw_tnames = str(kr.get("theme_names_kpl") or "").strip()
                            if raw_tnames:
                                for tn in raw_tnames.split(","):
                                    tn_c = tn.strip()
                                    if tn_c:
                                        live_fallback_members.append({"theme_code": f"KPL_{tn_c}", "theme_name": tn_c, "symbol": s})
                except MeoZError:
                    pass
                nuke_syms: set[str] = set()
                try:
                    for dr in down.result():
                        s = session_symbol(dr,td)
                        if s:
                            nuke_syms.add(s)
                except MeoZError:
                    pass

                merged_auc: list[dict[str, Any]] = []
                for r in remote_auc:
                    if session_matches(r, td):
                        venue = str(r.get("symbol") or "").strip().upper()
                        if "." in venue and venues.setdefault(venue[:6], venue) != venue:
                            ambiguous.add(venue[:6])
                    sym = session_symbol(r,td)
                    if not sym or not has_match(r):
                        continue
                    kr = kp_map.get(sym, {})
                    buy = safe_float(kr.get("auc_buy") or kr.get("buy_amt") or kr.get("main_buy"), 0.0)
                    sell = safe_float(kr.get("auc_sell") or kr.get("sell_amt") or kr.get("main_sell"), 0.0)
                    net = safe_float(
                        kr.get("auc_net_amount") or kr.get("auc_net") or kr.get("net_amt") or kr.get("main_net"),
                        buy - sell,
                    )
                    if sym in raw_rows:
                        ambiguous.add(sym[:6])
                    raw_rows[sym] = dict(r, symbol=sym, trade_date=td, auc_net=net, auc_buy=buy,
                                         auc_sell=sell, kp_nuke_flag=sym in nuke_syms)
                    merged_auc.append(
                        {
                            "symbol": sym,
                            "name": str(r.get("name") or kr.get("name") or sym)[:32],
                            "m_price": safe_float(r.get("m_price"), 0.0),
                            "auc_pct_chg": safe_float(r.get("auc_pct_chg"), 0.0),
                            "auc_amt": safe_float(r.get("auc_amt"), 0.0),
                            "auc_vol": safe_float(r.get("auc_vol"), 0.0),
                            "auc_vol_ratio": safe_float(r.get("auc_vol_ratio"), 0.0),
                            "auc_to_pre_vol_pct": safe_float(r.get("auc_to_pre_vol_pct"), 0.0),
                            "auc_to_pre_auc_vol_ratio": safe_float(r.get("auc_to_pre_auc_vol_ratio"), 0.0),
                            "auc_turnover_rate": safe_float(r.get("auc_turnover_rate"), 0.0),
                            "open_bid_pct": safe_float(r.get("open_bid_pct"), 0.0),
                            "auc_net": net,
                            "auc_buy": buy,
                            "auc_sell": sell,
                            "kp_nuke_flag": sym in nuke_syms,
                        }
                    )
                if merged_auc:
                    auc_rows = list({row["symbol"]: row for row in merged_auc}.values())
                    fresh_matches = True

            try:
                for fr in frames.result():
                    sym = session_symbol(fr,td)
                    if sym:
                        if not preview and (pair := seal_frames(fr)):
                            frames_v6[sym] = pair
                        s20, s25 = parse_fd_seal_amounts(fr)
                        entry = fd_map.setdefault(sym, {"symbol": sym, "ztwme_0920": 0.0, "ztwme_0925": 0.0})
                        if s20 > 0 and safe_float(entry.get("ztwme_0920"), 0.0) <= 0:
                            entry["ztwme_0920"] = s20
                        if s25 > 0:
                            entry["ztwme_0925"] = s25
            except MeoZError:
                pass

            try:
                for tr in themes.result():
                    if not session_matches(tr,td):
                        continue
                    burst_themes.append(tr)
                    tcode = str(tr.get("theme_symbol") or tr.get("theme_code") or tr.get("code") or tr.get("theme_name") or "").strip()
                    tname = str(tr.get("theme_name") or tr.get("name") or tcode).strip()
                    for m in tr.get("symbols") or tr.get("stocks") or []:
                        sym = normalize_symbol(str(m.get("symbol") if isinstance(m, dict) else m))
                        if tcode and sym:
                            live_fallback_members.append({"theme_code": tcode, "theme_name": tname, "symbol": sym})
            except MeoZError:
                pass
        except MeoZError:
            pass
        finally:
            ad.close()

    if not (preview or require_remote or fresh_matches):
        auc_rows = db.fetchall_dicts("SELECT * FROM daily_auction WHERE trade_date = ?", [td])
    if preview:
        for fd in fd_map.values():
            fd["ztwme_0925"]=0
    fresh_freeze_eligible = False
    if persist_olap and not preview and not getattr(db, "read_only", False) and fresh_matches:
        d_obj = date.fromisoformat(td)
        # Only a live first-freeze window [09:25, 09:26) owns the full date.
        # Recomputations or crossed-window fetches patch valid symbols and never upgrade to first freeze.
        # daily_auction has no observation stamp. A frozen row attests only to
        # the original match, so a later recomputation cannot replace or fill it.
        frozen = {str(row["symbol"]).upper() for row in db.fetchall_dicts(
            "SELECT symbol FROM auction_candidates_daily WHERE trade_date=? AND is_frozen=TRUE", [td]
        )}
        replace = not frozen and require_remote and in_commit_window(td, now_cn())
        merged = write_slice(
            db,
            """
            INSERT OR REPLACE INTO daily_auction
            (trade_date, symbol, name, m_price, auc_pct_chg, auc_amt, auc_vol,
             auc_vol_ratio, auc_to_pre_vol_pct, auc_to_pre_auc_vol_ratio,
             auc_turnover_rate, open_bid_pct, auc_net, auc_buy, auc_sell, kp_nuke_flag)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    d_obj,
                    r["symbol"],
                    str(r.get("name") or r["symbol"])[:32],
                    safe_float(r.get("m_price"), 0.0),
                    round(safe_float(r.get("auc_pct_chg"), 0.0), 3),
                    safe_float(r.get("auc_amt"), 0.0),
                    safe_float(r.get("auc_vol"), 0.0),
                    round(safe_float(r.get("auc_vol_ratio"), 0.0), 3),
                    round(safe_float(r.get("auc_to_pre_vol_pct"), 0.0), 3),
                    round(safe_float(r.get("auc_to_pre_auc_vol_ratio"), 0.0), 3),
                    round(safe_float(r.get("auc_turnover_rate"), 0.0), 3),
                    round(safe_float(r.get("open_bid_pct"), 0.0), 3),
                    safe_float(r.get("auc_net"), 0.0),
                    safe_float(r.get("auc_buy"), 0.0),
                    safe_float(r.get("auc_sell"), 0.0),
                    bool(r.get("kp_nuke_flag")),
                )
                for r in auc_rows if r["symbol"] not in frozen
            ],
            replace_day="daily_auction" if replace else "",
            read_merged_auction=not replace,
        )
        if replace and in_commit_window(td, now_cn()):
            fresh_freeze_eligible = True
        elif merged is not None:
            auc_rows = merged
        elif frozen:
            auc_rows = db.fetchall_dicts("SELECT * FROM daily_auction WHERE trade_date=?", [td])
    valid_rows = [row for row in auc_rows if has_match(row)]
    _LAST_INPUT_META.set(
        {
            "td": td,
            "raw_rows": list(raw_rows.values()) if fresh_matches else [dict(r) for r in valid_rows],
            "ambiguous": sorted(ambiguous),
            "frames": frames_v6, "ticks": {},
            "observed_at": observed_at.isoformat(),
            "fresh_freeze_eligible": bool(fresh_freeze_eligible and valid_rows),
            "fresh_matches": fresh_matches,
            "observed_matches": {
                r["symbol"]: dict(r)
                for r in valid_rows
            } if fresh_freeze_eligible else {},
            "require_remote": require_remote,
        }
    )
    return valid_rows, fd_map, kpl_members, live_fallback_members, burst_themes


