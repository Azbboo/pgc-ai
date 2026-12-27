"""Read legacy verdicts without rewriting historical reviews."""

from typing import Any

_OVERHEAT = {"一致防坑", "高位一致预警", "一致过热", "CROWDED_WARN"}
_PROMOTION = {"吹票预警", "吹票警惕", "高危吹票"}
_LEGACY_WARNING = "警惕吹票接盘！"
_LEGACY_NEUTRAL = (
    "没有同日人气排名和有效行情", "当前舆情热度温和", "具备一定市场辨识度但尚未过度一致",
)


def normalize_verdict(review: dict[str, Any]) -> None:
    if review.get("crosscheck_grade") != "一致防坑":
        return
    original = str(review.get("crosscheck_note") or "").strip()
    note = original.removeprefix(_LEGACY_WARNING).strip()
    if note.startswith(_LEGACY_NEUTRAL):
        review.update(crosscheck_grade="分歧观察", crosscheck_note=note)
    elif (
        original.startswith(_LEGACY_WARNING)
        and note.startswith(("人气位列第", "排名飙升"))
        and "且处于启动/低位换手阶段" in note
    ):
        review.update(crosscheck_grade="共振关注", crosscheck_note=note)


def _review_risk_flags(review: dict[str, Any], *, is_beacon: bool) -> list[str]:
    normalize_verdict(review)
    grade = review.get("crosscheck_grade")
    flags = []
    if grade in _PROMOTION:
        flags.append("吹票警惕")
    elif grade in _OVERHEAT:
        flags.append("一致过热")
    if is_beacon and review.get("stance") in ("BULL", "PULLBACK"):
        flags.append("明灯扎堆")
    return flags


def direction_flags(reviews: list[dict[str, Any]]) -> list[str]:
    flagged = [r for r in reviews if any(f != "明灯扎堆" for f in r["_rflags"])]
    beacons = {
        r.get("author_id") or r.get("author_name") for r in reviews if "明灯扎堆" in r["_rflags"]
    }
    flags = []
    if len(flagged) >= 2 and 100 * len(flagged) >= 35 * len(reviews):
        flags = [f for f in ("吹票警惕", "一致过热") if any(f in r["_rflags"] for r in flagged)]
    authors = {r.get("author_id") or r.get("author_name") for r in reviews}
    if len(beacons) >= 2 and 100 * len(beacons) >= 35 * len(authors):
        flags.append("明灯扎堆")
    return flags
