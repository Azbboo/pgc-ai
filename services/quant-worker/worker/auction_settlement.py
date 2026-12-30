"""V6 settlement cannot trigger writes to the legacy calibration table."""


def needs_legacy_bands(summary, *, manual=False):
    if not isinstance(summary, dict):
        return bool(summary)
    if "v5_settled" not in summary and "has_settleable" not in summary and manual:
        return True
    return bool(summary.get("v5_settled", summary.get("settled")) or summary.get("calibration_needed"))
