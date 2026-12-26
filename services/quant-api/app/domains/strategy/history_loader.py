"""Assemble the full market history under the repository single-flight lock."""

from typing import Any

from duckdb import CatalogException

from app.domains.market.emotion_service import strategy_inputs
from app.domains.strategy.bundle_loader import (
    apply_dynamic_qfq_to_bars,
    index_theme_flow_with_name_aliases,
    load_adr007_bundle_extras,
    load_industry_revisions,
)
from app.domains.strategy.compact_rows import AuctionRow, BarRow, ValuationRow, iter_olap_tuple_chunks
from app.domains.strategy.score_inputs import atr_reference, cross_strength
from app.domains.strategy.seat_profiles import load_seat_profiles
from app.engines.call_auction import format_tail_feature_row
from app.engines.strategy_arena import MarketHistoryBundle
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float


def _load_market_history_bundle_unlocked(
    db: DuckDBClient,
    *,
    max_days: int,
    as_of: str | None = None,
    eval_days: int | None = None,
    skip_tables: frozenset[str] = frozenset(),
) -> MarketHistoryBundle:
    str_pool: dict[str, str] = {}

    def intern(val: str) -> str:
        return str_pool.setdefault(val, val)

    date_rows = db.fetchall_tuples(
        """
        SELECT DISTINCT CAST(trade_date AS VARCHAR) AS td
        FROM screener_daily_snapshot
        WHERE trade_date <= ?
        ORDER BY trade_date DESC
        LIMIT ?
        """,
        [as_of or "9999-12-31", max_days],
    )
    dates = sorted([intern(str(r[0])[:10]) for r in date_rows if r and r[0]])
    del date_rows
    if not dates:
        return MarketHistoryBundle([], {}, {}, {}, {}, {}, {}, {}, {})

    # Prices, adjustment factors, limits and market state span the entire structural warmup.
    start = 0 if eval_days is None else max(0, len(dates) - max(1, eval_days))
    signal_td = dates[start]
    prior_td = dates[max(0, start - 1)]  # Auction industry and last published membership.
    seats_td = dates[max(0, start - 2)]  # Three-session net buys use summary, seats and turnover.
    min_td = dates[0]
    date_to_idx = {d: i for i, d in enumerate(dates)}

    industry_map = load_industry_revisions(db, min_td, dates[-1])

    # 2. Daily bars (chunked tuple stream + compact BarRow eliminates 2x peak copy)
    bars_by_date: dict[str, list[dict[str, Any]]] = {d: [] for d in dates}
    bars_by_sym: dict[str, dict[str, dict[str, Any]]] = {}
    for bar_chunk in iter_olap_tuple_chunks(
        db,
        """
        SELECT CAST(s.trade_date AS VARCHAR) AS td, UPPER(s.symbol) AS symbol, s.name,
               s.open, s.high, s.low, s.close, s.prev_close, s.pct_chg, s.vol, s.amount_yi,
               COALESCE(
                   NULLIF(a.adj_factor, 0),
                   CASE WHEN s.adj_factor IS NOT NULL AND s.adj_factor > 0 AND ABS(s.adj_factor - 1.0) > 1e-6
                        THEN s.adj_factor ELSE NULL END
               ) AS adj_factor
        FROM screener_daily_snapshot s
        LEFT JOIN stock_adj_factors a ON a.trade_date = s.trade_date AND UPPER(a.symbol) = UPPER(s.symbol)
        WHERE s.trade_date BETWEEN ? AND ?
        ORDER BY s.trade_date ASC
        """,
        [min_td, dates[-1]],
    ):
        for td_raw, sym_raw, name_raw, o_v, h_v, l_v, c_v, pc_v, pct_v, vol_v, amt_v, adj_v in bar_chunk:
            td = intern(str(td_raw)[:10])
            if td not in date_to_idx:
                continue
            sym = intern(str(sym_raw).upper())
            c_raw = safe_float(c_v)
            item: Any = BarRow(
                td,
                sym,
                intern(str(name_raw)),
                safe_float(o_v),
                safe_float(h_v),
                safe_float(l_v),
                c_raw,
                safe_float(pc_v),
                safe_float(pct_v),
                safe_float(vol_v),
                safe_float(amt_v),
                safe_float(adj_v, 0.0),
            )
            bars_by_date[td].append(item)
            bars_by_sym.setdefault(sym, {})[td] = item
    atr_pool = atr_reference(bars_by_sym, dates[max(0, start - 1):])
    apply_dynamic_qfq_to_bars(bars_by_sym, dates)

    # 3. Limit pool history
    lim_rows = db.fetchall_tuples(
        """
        SELECT CAST(trade_date AS VARCHAR) AS td, UPPER(symbol) AS symbol, name,
               limit_type, is_break, limit_times, fd_amount_yi, first_time, open_times, close, pct_chg, amount_yi
        FROM limit_pool_history
        WHERE trade_date BETWEEN ? AND ?
        """,
        [min_td, dates[-1]],
    )
    limits_by_date: dict[str, dict[str, dict[str, Any]]] = {}
    for td_raw, sym_raw, name_raw, lt_raw, brk_raw, ltimes_raw, fd_raw, ft_raw, ot_raw, c_v, pct_v, amt_v in lim_rows:
        td = intern(str(td_raw)[:10])
        sym = intern(str(sym_raw).upper())
        limits_by_date.setdefault(td, {})[sym] = {
            "symbol": sym,
            "name": intern(str(name_raw)),
            "limit_type": intern(str(lt_raw or "u")),
            "is_break": bool(brk_raw),
            "limit_times": int(ltimes_raw or 1),
            "fd_amount_yi": safe_float(fd_raw),
            "first_time": intern(str(ft_raw or "15:00")),
            "open_times": int(ot_raw) if ot_raw is not None else None,
            "close": safe_float(c_v),
            "pct_chg": safe_float(pct_v),
            "amount_yi": safe_float(amt_v),
        }
    del lim_rows

    # 4. Market pulse daily
    pulse_by_date, emotion_by_date = strategy_inputs(db, dates)

    # 5. LHB summary & hot ranks
    lhb_by_date: dict[str, dict[str, dict[str, Any]]] = {}
    if "lhb" not in skip_tables or "seat_profiles" not in skip_tables:
        # Duplicate seats are identified against the published side totals even
        # in trend-only scans that do not retain the full board summaries.
        lhb_rows = db.fetchall_dicts(
            """
            SELECT CAST(trade_date AS VARCHAR) AS td, UPPER(symbol) AS symbol, name,
                   buy_yi, sell_yi, net_yi, seat_profile, profile_note
            FROM intel_lhb_summary
            WHERE trade_date BETWEEN ? AND ?
            """,
            [seats_td, dates[-1]],
        )
        for r in lhb_rows:
            td = intern(str(r["td"])[:10])
            lhb_by_date.setdefault(td, {})[intern(str(r["symbol"]).upper())] = r
        del lhb_rows

    hot_by_date: dict[str, dict[str, dict[str, Any]]] = {}
    if "hot" not in skip_tables:
        hot_rows = db.fetchall_dicts(
            """
            SELECT CAST(trade_date AS VARCHAR) AS td, UPPER(symbol) AS symbol,
                   MIN(rank_num) AS rank_num, MAX(rank_change) AS rank_change, MAX(heat_score) AS heat_score
            FROM intel_hot_ranks
            WHERE trade_date BETWEEN ? AND ?
            GROUP BY trade_date, UPPER(symbol)
            """,
            [prior_td, dates[-1]],
        )
        for r in hot_rows:
            td = intern(str(r["td"])[:10])
            hot_by_date.setdefault(td, {})[intern(str(r["symbol"]).upper())] = r
        del hot_rows

    # 6. ADR-006 wide-table context (unified emotion, valuation, theme flow & KPL/JX members, seat win-rate)
    val_from = signal_td if ("auction" in skip_tables and "seat_profiles" in skip_tables) else seats_td
    valuation_by_date: dict[str, dict[str, Any]] = {}
    for val_chunk in iter_olap_tuple_chunks(
        db,
        """
        SELECT CAST(trade_date AS VARCHAR) AS td, UPPER(symbol) AS symbol,
               circ_mv_yi, free_mv_yi, total_mv_yi, turnover_rate, turnover_rate_f,
               volume_ratio, pe_ttm, pb, ps_ttm, dv_ratio
        FROM daily_valuation
        WHERE trade_date BETWEEN ? AND ?
        """,
        [val_from, dates[-1]],
    ):
        for td_raw, sym_raw, cmv, fmv, tmv, tr, trf, vr, pe, pb, ps, dv in val_chunk:
            td = intern(str(td_raw)[:10])
            sym = intern(str(sym_raw).upper())
            valuation_by_date.setdefault(td, {})[sym] = ValuationRow(
                td, sym, cmv, fmv, tmv, tr, trf, vr, pe, pb, ps, dv,
            )

    tf_rows = db.fetchall_dicts(
        """
        SELECT CAST(trade_date AS VARCHAR) AS td, theme_code, theme_name,
               close_idx, mf_net_yi, above_ma10, cum_5d_pct
        FROM theme_daily_flow
        WHERE trade_date BETWEEN ? AND ?
        """,
        [signal_td, dates[-1]],
    )
    theme_flow_by_date = index_theme_flow_with_name_aliases(tf_rows)
    del tf_rows

    extras = load_adr007_bundle_extras(
        db, signal_td, dates[-1], intern=intern, members_from=prior_td,
        benchmark_from=dates[max(0, start - 20)], etf_from=dates[max(0, start - 5)],
        trade_dates=dates,
    )
    symbol_themes_by_date: dict[str, dict[str, list[tuple[str, str]]]] = {}
    seen_sym_th: dict[tuple[str, str], set[tuple[str, str]]] = {}
    for td, sym_map in extras["symbol_sectors_by_date"].items():
        for sym, sec_list in sym_map.items():
            for sec in sec_list:
                if sec.get("level") in ("CONCEPT", "INDUSTRY"):
                    pair = (intern(str(sec["sector_code"])), intern(str(sec.get("sector_name") or sec["sector_code"])))
                    if pair not in seen_sym_th.setdefault((td, sym), set()):
                        seen_sym_th[(td, sym)].add(pair)
                        symbol_themes_by_date.setdefault(td, {}).setdefault(sym, []).append(pair)
    auction_themes: dict[str, dict[str, list[tuple[str, str]]]] = {}
    skip_auction_themes = "auction_themes" in skip_tables
    if skip_auction_themes:
        kpl_rows = db.fetchall_tuples(
            """
            SELECT CAST(trade_date AS VARCHAR) AS td, UPPER(symbol) AS symbol,
                   theme_code, theme_name
            FROM theme_kpl_members
            WHERE theme_code NOT LIKE 'KPLLIB:%' AND trade_date BETWEEN ? AND ?
            """,
            [signal_td, dates[-1]],
        )
    else:
        kpl_rows = db.fetchall_tuples(
            """
            SELECT CAST(trade_date AS VARCHAR) AS td, UPPER(symbol) AS symbol,
                   theme_code, theme_name
            FROM theme_kpl_members
            WHERE theme_code NOT LIKE 'KPLLIB:%' AND trade_date BETWEEN COALESCE((SELECT MAX(trade_date) FROM theme_kpl_members WHERE theme_code NOT LIKE 'KPLLIB:%' AND trade_date <= ?), ?)
                                 AND ?
            """,
            [min_td, min_td, dates[-1]],
        )
    for td_raw, sym_raw, tc_raw, tn_raw in kpl_rows:
        td = intern(str(td_raw)[:10])
        sym = intern(str(sym_raw).upper())
        tc = intern(str(tc_raw))
        pair = (tc, intern(str(tn_raw or tc)))
        if not skip_auction_themes and tc and not tc.startswith("IND:"):
            auction_themes.setdefault(td, {}).setdefault(sym, []).append(pair)
        if td < min_td:
            continue
        if pair not in seen_sym_th.setdefault((td, sym), set()):
            seen_sym_th[(td, sym)].add(pair)
            symbol_themes_by_date.setdefault(td, {}).setdefault(sym, []).append(pair)
    del kpl_rows
    del seen_sym_th

    # Before the first recorded theme list, use only the same dated fallback as the matrix.
    if not skip_auction_themes:
        first = min(auction_themes, default="9999-12-31")
        if first > min_td and db.fetch_scalar("SELECT COUNT(*) FROM theme_members_cache WHERE trade_date < ?", [first]):
            from app.domains.auction.sector_members_helper import load_theme_members_for_date

            for day in dates:
                if day >= first:
                    break
                for row in load_theme_members_for_date(db, day):
                    pair = (row["theme_code"], row["theme_name"])
                    auction_themes.setdefault(day, {}).setdefault(row["symbol"], []).append(pair)

    auction_by_date: dict[str, dict[str, Any]] = {}
    if "auction" not in skip_tables:
        for auc_chunk in iter_olap_tuple_chunks(
            db,
            """
            SELECT CAST(trade_date AS VARCHAR) AS td, UPPER(symbol) AS symbol, name,
                   m_price, auc_pct_chg, auc_amt, auc_vol, auc_vol_ratio,
                   auc_to_pre_vol_pct, auc_to_pre_auc_vol_ratio, auc_net,
                   auc_buy, auc_sell, kp_nuke_flag, open_bid_pct, auc_turnover_rate
            FROM daily_auction
            WHERE trade_date BETWEEN ? AND ?
            """,
            [signal_td, dates[-1]],
        ):
            for td_raw, sym_raw, name_raw, mp, apc, aa, av, avr, atp, atpa, anet, abuy, asell, knf, obp, turnover in auc_chunk:
                td = intern(str(td_raw)[:10])
                sym = intern(str(sym_raw).upper())
                auction_by_date.setdefault(td, {})[sym] = AuctionRow(
                    td,
                    sym,
                    intern(str(name_raw or "")),
                    mp,
                    apc,
                    aa,
                    av,
                    avr,
                    atp,
                    atpa,
                    anet,
                    abuy,
                    asell,
                    knf,
                    safe_float(obp),
                    safe_float(turnover),
                )

    auction_tick_features_by_date: dict[str, dict[str, dict[str, Any]]] = {}
    if "auction_tick_features" not in skip_tables:
        try:
            tick_rows = db.fetchall_dicts(
                "SELECT * FROM daily_auction_tick_features WHERE trade_date BETWEEN ? AND ? AND tick_count > 0",
                [signal_td, dates[-1]],
            )
        except CatalogException:
            tick_rows = []  # Older read-only archives have no tick features.
        for row in tick_rows:
            td = intern(str(row["trade_date"])[:10])
            if td in date_to_idx:
                feature = format_tail_feature_row(row)
                auction_tick_features_by_date.setdefault(td, {})[intern(feature["symbol"])] = feature
        del tick_rows

    fd_frames_by_date: dict[str, dict[str, dict[str, Any]]] = {}
    if "fd_frames" not in skip_tables:
        fd_rows = db.fetchall_tuples(
            """
            SELECT CAST(trade_date AS VARCHAR) AS td, UPPER(symbol) AS symbol,
                   ztwme_0920, ztwme_0925, seal_state, fd_ratio
            FROM daily_auction_fd_frames
            WHERE trade_date BETWEEN ? AND ?
            """,
            [signal_td, dates[-1]],
        )
        for td_raw, sym_raw, z20, z25, sstate, fdr in fd_rows:
            td = intern(str(td_raw)[:10])
            sym = intern(str(sym_raw).upper())
            fd_frames_by_date.setdefault(td, {})[sym] = {
                "td": td,
                "symbol": sym,
                "ztwme_0920": z20,
                "ztwme_0925": z25,
                "seal_state": intern(str(sstate)) if sstate is not None else None,
                "fd_ratio": fdr,
            }
        del fd_rows

    seat_winrate_map: dict[str, dict[str, Any]] = {}
    if "seat_winrate" not in skip_tables:
        try:
            from app.domains.review.seat_analytics_service import get_cached_trader_winrate_map

            seat_winrate_map = {} if as_of else get_cached_trader_winrate_map(db, days=30)
        except Exception:
            seat_winrate_map = {}

    bundle = MarketHistoryBundle(
        dates=dates,
        evaluation_days=eval_days,
        atr_reference=atr_pool,
        cross_strength_by_date=cross_strength(db, prior_td, dates[-1]),
        date_to_idx=date_to_idx,
        bars_by_date=bars_by_date,
        bars_by_sym=bars_by_sym,
        limits_by_date=limits_by_date,
        industry_map=industry_map,
        pulse_by_date=pulse_by_date,
        lhb_by_date=lhb_by_date,
        hot_by_date=hot_by_date,
        emotion_by_date=emotion_by_date,
        valuation_by_date=valuation_by_date,
        theme_flow_by_date=theme_flow_by_date,
        symbol_themes_by_date=symbol_themes_by_date,
        auction_themes_by_date=auction_themes,
        auction_by_date=auction_by_date,
        auction_tick_features_by_date=auction_tick_features_by_date,
        fd_frames_by_date=fd_frames_by_date,
        seat_winrate_map=seat_winrate_map,
        benchmark_by_date=extras["benchmark_by_date"],
        etf_flow_by_date=extras["etf_flow_by_date"],
        capital_flow_by_date=extras["capital_flow_by_date"],
        fundamental_risk_by_sym=extras["fundamental_risk_by_sym"],
        sector_universe_by_date=extras["sector_universe_by_date"],
        symbol_sectors_by_date=extras["symbol_sectors_by_date"],
    )
    if start >= 5:
        from app.engines.strategy_arena.scoring import etf_ranks

        bundle.opening_etf_ranks[prior_td] = etf_ranks(bundle, prior_td)
    if "seat_profiles" not in skip_tables:
        bundle.seat_profiles_by_date = load_seat_profiles(db, bundle, since=seats_td)
    if "lhb" in skip_tables:
        lhb_by_date.clear()
    return bundle
