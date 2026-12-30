"""Yesterday's universe, today's auction, absolute position within each theme."""

from .sector_strength import compute_sector_strength_v3


def causal_sectors(rows, members):
    # Stable sort on symbol breaks equal-percentage ties in the shared engine.
    ordered = sorted(rows, key=lambda r: r["symbol"])
    return compute_sector_strength_v3(
        ordered, sorted(members, key=lambda m: (m["symbol"], m["theme_code"])), is_live_today=False
    )


def best_sector(sym, sectors):
    choices = []
    for code, name in sectors["sym_themes"].get(sym, ()):
        info = sectors["theme_scores"].get(code)
        if not info:
            continue
        count = info["stock_count"]
        if 15 <= count < 30 and info["strong_cnt"] < 3:
            continue
        score = max(10, min(13 if count > 250 else 20, int(info["sector_score"])))
        rank = sectors["theme_peer_ranks"][code][sym]
        if rank > 6:
            score = min(12, score)
        elif rank > 3:
            score = max(10, round(score * 0.8))
        choices.append((-score, rank, code, name))
    neg, rank, code, name = min(choices, default=(-10, 99, "", ""))
    return dict(
        sector_name=name,
        sector_score=-neg,
        peer_rank=rank,
        sector_bonus_v6=min(4, -neg - 10),
        _theme_code=code,
    )
