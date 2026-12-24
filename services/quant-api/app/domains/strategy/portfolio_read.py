"""Adapt frozen ledger rows without rescanning strategies or consulting future outcomes."""

from bisect import bisect_right
from collections import defaultdict

from app.domains.market.regime_router import regime_series
from app.domains.market.sessions import recent_sessions
from app.domains.strategy.version_params import version_exit
from app.engines.strategy_arena.as_of import Revisions
from app.engines.strategy_arena.global_portfolio import SHADOW_CORE8, simulate_global_portfolio


def _legacy_groups(db, bundle, picks):
    """Only fetch missing dated concept groups for old ledger symbols. Same five-session fallback."""
    required = defaultdict(list)
    for p in picks:
        f = p["factors"]
        if "risk_themes" in f:
            continue
        idx = bundle.date_to_idx[p["trade_date"]] - int(p.get("entry_mode") == "AUCTION_OPEN")
        if idx < 0:
            continue
        day = bundle.dates[idx]
        sym = p["symbol"]
        industries = bundle.industry_map
        if isinstance(industries, Revisions):
            changes = industries.history.get(sym, [])
            n = bisect_right(changes, day, key=lambda x: x[0])
            if n:
                f["risk_industry"] = changes[n - 1][1]
        required[day, sym].append(f)
    if not required:
        return
    days, symbols = zip(*required, strict=True)
    first, last = recent_sessions(min(days), 6)[0], max(days)
    sessions = [str(d)[:10] for d, in db.fetchall_tuples(
        """SELECT DISTINCT trade_date FROM sector_member_map
           WHERE level='CONCEPT' AND trade_date BETWEEN ? AND ? ORDER BY 1""", [first, last],
    )]
    if not sessions:
        return
    missing = defaultdict(list)
    for day in set(days):
        i = bisect_right(sessions, day)
        if i and sessions[i - 1] >= recent_sessions(day, 6)[0]:
            missing[sessions[i - 1]].append(day)
    for day, sym, theme in db.fetchall_tuples(
        """SELECT trade_date, symbol, sector_code FROM sector_member_map
           WHERE level='CONCEPT' AND trade_date BETWEEN ? AND ?
             AND symbol IN (SELECT unnest(?::VARCHAR[]))""", [first, last, sorted(set(symbols))],
    ):
        for target in missing.get(str(day)[:10], ()):
            for f in required.get((target, sym), ()):
                f.setdefault("risk_themes", []).append(theme)


def portfolio_summary(db, bundle, dates, versions):
    picks = []
    for version, rows in versions:
        sid = version["strategy_id"]
        if version["status"] == "ACTIVE" and sid in SHADOW_CORE8:
            tag = version_exit(version)
            picks.extend({**row, "strategy_id": sid, "version_tag": tag} for row in rows)
    if not picks:
        return {}
    _legacy_groups(db, bundle, picks)
    states = regime_series(db, dates)
    active = simulate_global_portfolio(bundle, dates, picks, states)
    shadow = simulate_global_portfolio(bundle, dates, picks, states, shadow=True)
    for point in active["equity_curve"]:
        point.pop("holdings")
    shadow.pop("equity_curve")
    return dict(global_portfolio=active, shadow_portfolio=shadow)
