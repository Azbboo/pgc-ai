"""V6 never reads or publishes legacy calibration bands."""

from .case_evidence import case_digest
from .time_rules import prior_session, utc_stamp
from .v6_samples import samples


def adjustments(rows):
    from .calibration_service import _BAND_DEFS, _band_for_prob

    result = {}
    for key, _, _, mid in _BAND_DEFS:
        group = [row for row in rows if _band_for_prob(row["fv"]["dual_ai_raw"]) == key]
        if len(group) >= 20:
            rate = 100 * sum(r["is_big_meat"] for r in group) / len(group)
            result[key] = round(max(-18, min(3, rate - mid)), 1)
    return result


def calibration_snapshot(db, day):
    cutoff, prev = utc_stamp(day, 9, 15), prior_session(day)
    rows = samples(db, before_day=prev, closed=prev, cutoff=cutoff, limit=2000) if prev else []
    return {
        "adjustments": adjustments(rows),
        "count": len(rows),
        "cutoff_utc": cutoff.isoformat() + "Z",
        "digest": case_digest([[r["outcome_id"], r["fv"]["dual_ai_raw"], r["is_big_meat"]] for r in rows]),
    }, rows
