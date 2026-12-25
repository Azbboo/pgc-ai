"""Cross-sectional evidence frozen at the uncrossing print or at the closing bell."""

from bisect import bisect_left, bisect_right
from collections import defaultdict
from collections.abc import Mapping
from math import fsum
from statistics import fmean
from types import MappingProxyType
from typing import Any

from app.domains.cross_market.subtheme_catalog import CATALOG
from app.domains.market.pulse_fields import observed
from app.domains.sector.super_sectors import resolve_super_sector_for_industry
from app.utils.math_safe import clamp, safe_float

from .as_of import industries_on
from .board_scale import board_scale_for_symbol
from .exit_risk import signal_atr_fraction
from .models import AUCTION_STRATEGY_IDS, STRATEGY_BY_ID, MarketHistoryBundle
from .observed import main_flow
from .stock_dna import compute_stock_dna

Row = dict[str, Any]
History = dict[str, dict[str, list[float] | dict[str, list[float]]]]
WEIGHTS = dict(low_atr_14=.20, dna_score=.30, raw_score=.25, mf_pct_board=.12,
               etf_inflow_3d5d=.05, lhb_real=.05, s56_us=.03)
SMALL = {"sector_resonance_trend", "inst_vcp_breakout", "mainline_leader_dip",
         "chan_structure_buy", "breakout_pullback_vcp"}


def clean_industry(value: object) -> str:
    label = str(value or "").strip()
    return "未分类" if label in {"", "其他", "未知", "--", "A股"} else label


def risk_track(sid: str) -> str:
    if sid in SMALL:
        return "trend_small"
    if sid == "trend_core_dip_v2":
        return "trend_large"
    if sid == "consumer_dividend_rotation":
        return "defensive"
    return "short_term"


def percentile(sorted_values: list[float], value: float) -> float:
    """Empirical midrank. Ties and singletons stay centered."""
    if not sorted_values:
        return .5
    return (bisect_left(sorted_values, value) + bisect_right(sorted_values, value)) / (2 * len(sorted_values))


def _ranks(values: dict[str, float]) -> dict[str, float]:
    ordered = sorted(values.values())
    return {k: percentile(ordered, v) for k, v in values.items()}


def board_ranks(bundle: MarketHistoryBundle, day: str) -> Mapping[str, float]:
    cache = bundle.eval_cache
    active = (cache.accepts(bundle) and bundle.bars_by_sym is cache.bars
              and bundle.capital_flow_by_date is cache.capital)
    rows = bundle.capital_flow_by_date.get(day)
    if active and day in cache.board_ranks:
        source, result = cache.board_ranks[day]
        if source is rows:
            return result
    pools: tuple[dict[str, float], dict[str, float]] = ({}, {})
    for sym, row in (rows or {}).items():
        bar = bundle.bars_by_sym.get(sym, {}).get(day, {})
        amount = safe_float(bar.get("raw_amount_yi", bar.get("amount_yi")))
        net = main_flow(row, amount)
        if net is not None:
            pools[board_scale_for_symbol(sym) > 1][sym] = net / amount
    result = _ranks(pools[0]) | _ranks(pools[1])
    if active:
        result = MappingProxyType(result)
        cache.board_ranks[day] = rows, result
    return result


def etf_ranks(bundle: MarketHistoryBundle, day: str) -> Mapping[str, float]:
    cache = bundle.eval_cache
    if not cache.accepts(bundle) or bundle.etf_flow_by_date is not cache.etfs:
        return _etf_ranks(bundle, day)
    if day not in cache.etf_ranks_by_day:
        cache.etf_ranks_by_day[day] = MappingProxyType(_etf_ranks(bundle, day))
    return cache.etf_ranks_by_day[day]


def _etf_ranks(bundle: MarketHistoryBundle, day: str) -> dict[str, float]:
    """Compare like units. Require consecutive observed sessions including the signal."""
    end = bundle.date_to_idx[day] + 1
    dates = bundle.dates[max(0, end - 5):end]
    if not bundle.etf_flow_by_date.get(day):
        return {}
    result = {}
    for key in ("est_net_inflow_yi", "share_chg_wan"):
        flows = defaultdict(lambda: defaultdict(float))
        for d in dates:
            for row in bundle.etf_flow_by_date.get(d, []):
                val = observed(row.get(key))
                if row.get("super_sector_id") and val is not None:
                    flows[row["super_sector_id"]][d] += val
        scores = defaultdict(list)
        for size in (3, 5):
            window = dates[-size:]
            if len(window) != size:
                continue
            totals = {s: fsum(values[d] for d in window) for s, values in flows.items()
                      if all(d in values for d in window)}
            for sector, rank in _ranks(totals).items():
                scores[sector].append(rank)
        for s, ranks in scores.items():
            result.setdefault(s, fmean(ranks))
    return result


def grade(score: float, dna: float | None, atr: float | None, noise: bool) -> tuple[str, str | None]:
    if score < 90:
        return ("A" if score >= 70 else "B"), None
    reasons = []
    if dna is None or dna < 50:
        reasons.append("股性样本不足降档" if dna is None else "股性偏弱降档")
    if atr is None or atr > .065:
        reasons.append("波动样本不足降档" if atr is None else "波动偏高降档")
    if noise:
        reasons.append("龙虎榜席位杂音降档")
    return ("A", "、".join(reasons)) if reasons else ("S", None)


def _seats(row: Row) -> tuple[float | None, bool]:
    if any(row.get(k) for k in ("has_fake_inst", "is_dominant_fake_inst", "has_lasa_crowd", "has_quant_dominant")):
        return 0., True
    if not row:
        return None, False
    net = safe_float(row.get("high_inst_net_yi")) + safe_float(row.get("high_hot_net_yi"))
    return (1. if net > 0 else .5), False


def _context(bundle: MarketHistoryBundle, day: str, sym: str, industry: str, published: str):
    members = bundle.symbol_sectors_by_date.get(day, {}).get(sym, ())
    groups = {r.get("sector_code") for r in members if r.get("level") == "SUPER" and r.get("sector_code")}
    fallback = resolve_super_sector_for_industry(industry)
    if not groups and fallback:
        groups.add(fallback[0])
    concepts = {str(r["sector_code"]) for r in members if r.get("level") == "CONCEPT" and r.get("sector_code")}
    labels = {r.get("sector_name") for r in members} | {name for _, name in bundle.symbol_themes_by_date.get(day, {}).get(sym, [])}
    mapped = {t.code for t in CATALOG if sym.split(".")[0] in t.anchors or labels.intersection(t.concepts)}
    pulse = bundle.cross_strength_by_date.get(published, {})
    return groups, sorted(concepts | mapped), max((pulse[c] for c in mapped if c in pulse), default=None)


def clock(sid: str, mode: str | None = None) -> str:
    if sid in AUCTION_STRATEGY_IDS:
        return "AUCTION_OPEN"
    return mode or STRATEGY_BY_ID.get(sid, {}).get("default_params", {}).get("entry_mode") or "CLOSE"


class Samples(list):
    """Keep the clock alongside full samples even when the strategy overrides its usual entry."""
    def __init__(self, values, phase):
        super().__init__(values)
        self.phase = phase


def _score_group(bundle: MarketHistoryBundle, day: str, rows: dict[str, list[Row]], phase: str) -> None:
    auction = phase == "AUCTION_OPEN"
    idx = bundle.date_to_idx[day]
    cutoff = idx - int(auction)
    if cutoff < 0 or not any(rows.values()):
        return
    asof = bundle.dates[cutoff]
    industries = industries_on(bundle, asof)
    # The one-session API projection does not include yesterday's capital table.
    # Stay neutral at 09:25 in *all* projections, including long historical replays.
    mf = {} if auction else board_ranks(bundle, asof)
    # End-of-day publications may only inform a subsequent order.
    published = day if phase == "NEXT_OPEN" and day != bundle.intraday_day else (bundle.dates[idx-1] if idx else "")
    etfs = (bundle.opening_etf_ranks.get(published) or etf_ranks(bundle, published)) if published else {}
    symbols = {p["symbol"] for picks in rows.values() for p in picks}
    atrs = {sym: v for sym in symbols if (v := signal_atr_fraction(bundle, sym, cutoff)) > 0}
    pool = bundle.atr_reference.get(asof)
    if pool is None:
        # Live overlays have no precomputed cross-section. Never include a later session.
        pool = sorted(round(v, 10) for sym, bars in bundle.bars_by_sym.items()
                      if asof in bars and (v := signal_atr_fraction(bundle, sym, cutoff)) > 0)
    volatility = {sym: percentile(pool, round(v, 10)) for sym, v in atrs.items()}
    mode = "auction" if auction else "daily"
    memo = bundle.scan_dna_cache if bundle.scan_dna_cache is not None else {}
    for sid, picks in rows.items():
        raw_pool = sorted(v for p in picks if (v := observed(p.get("score"))) is not None)
        for p in picks:
            f = p.setdefault("factors", {})
            sym = p["symbol"]
            key = (idx, sym, mode)
            if key not in memo:
                memo[key] = compute_stock_dna(bundle, sym, idx, scale_mode=mode)
            dna = memo[key]
            quality = observed(dna.get("dna_score")) if dna.get("depth", 0) >= 5 else None
            industry = clean_industry(industries.get(sym, p.get("industry")))
            groups, themes, cross = _context(bundle, asof, sym, industry, published)
            inflows = [etfs[s] for s in sorted(groups) if s in etfs]
            seats, noise = _seats(bundle.seat_profiles_by_date.get(published, {}).get(sym, {}))
            raw = observed(p.get("score"))
            values = dict(
                low_atr_14=1 - volatility[sym] if sym in volatility else None,
                dna_score=quality / 100 if quality is not None else None,
                raw_score=percentile(raw_pool, raw) if raw is not None else None,
                mf_pct_board=mf.get(sym), etf_inflow_3d5d=fmean(inflows) if inflows else None,
                lhb_real=seats, s56_us=cross,
            )
            scaled = {k: .5 if v is None else clamp(v, 0., 1.) for k, v in values.items()}
            breakdown = {k: dict(score=round(100 * v, 2), missing=values[k] is None) for k, v in scaled.items()}
            # Existing exit contracts store ATR in percentage points, never fractional units.
            f.update(raw_score=raw, s_raw=round(fsum(w * scaled[k] for k, w in WEIGHTS.items()), 10),
                     factor_breakdown=breakdown, score_as_of=asof, score_track=risk_track(sid),
                     score_clock=phase, published_through=published or None,
                     score_dna=quality, seat_noise=noise, risk_industry=industry, risk_themes=themes,
                     atr_14_pct=atrs[sym] * 100 if sym in atrs else None)


def score_day(bundle: MarketHistoryBundle, day: str, candidates: dict[str, list[Row]], history: History) -> None:
    """Score a complete day before slicing. History belongs to this scan, never a process singleton."""
    idx = bundle.date_to_idx[day]
    window = bundle.dates[max(0, idx - 25):idx]
    groups = defaultdict(lambda: defaultdict(list))
    for sid, picks in candidates.items():
        for pick in picks:
            mode = pick.get("entry_mode") or (pick.get("factors") or {}).get("entry_mode")
            phase = clock(sid, mode)
            if day == bundle.intraday_day and phase == "CLOSE":
                phase = "INTRADAY"
            groups[phase][sid].append(pick)

    samples_by_strategy = defaultdict(dict)
    for phase, group in groups.items():
        if phase == "AUCTION_OPEN" and not idx:
            continue
        _score_group(bundle, day, group, phase)
        for sid, picks in group.items():
            samples_by_strategy[sid][phase] = Samples((p["factors"]["s_raw"] for p in picks), phase)
    today = {}
    for sid, samples in samples_by_strategy.items():
        picks = candidates[sid]
        for phase, values in samples.items():
            ref_phase = "CLOSE" if day == bundle.intraday_day and phase == "INTRADAY" else phase
            reference = []
            for d in window:
                prior_samples = history.get(d, {}).get(sid, ())
                if isinstance(prior_samples, dict):
                    reference.extend(prior_samples.get(ref_phase, ()))
                elif getattr(prior_samples, "phase", clock(sid)) == ref_phase:
                    reference.extend(prior_samples)
            _rank_group(groups[phase][sid], sorted(reference), sorted(values))
        # Keep the historical array representation for ordinary single-phase scans.
        today[sid] = next(iter(samples.values())) if len(samples) == 1 else samples
        # Hunter ties already carry the exact, unrounded auction order.
        picks.sort(key=lambda p: (bool(p["factors"].get("tail_hard_block")), -p["score"],
                                  "" if sid == "auction_hunter" else p["symbol"]))
        for rank, p in enumerate(picks, 1):
            p["rank_idx"] = rank
        if picks:
            # Preserve the full comparison set even if the ledger only stores the top twelve.
            picks[0]["factors"]["score_samples"] = today[sid]
    history[day] = {**history.get(day, {}), **today}


def _rank_group(picks: list[Row], rolling: list[float], peers: list[float]) -> None:
    for p in picks:
        f = p["factors"]
        prior = percentile(rolling, f["s_raw"])
        current = percentile(peers, f["s_raw"]) if rolling and len(peers) >= 4 else prior
        score = round(100 * (.6 * prior + .4 * current), 4)
        g, reason = grade(score, f["score_dna"], (f["atr_14_pct"] or 0) / 100 or None, f["seat_noise"])
        if f.get("tail_hard_block"):
            g, reason = "B", "竞价尾段砸盘降档"
        f.update(percentile_score=score, s_veto_reason=reason)
        p.update(score=score, grade=g)
