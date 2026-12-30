"""Public strategy names on response copies, after evidence and pool membership checks."""

RESONANCE = "r08_weak_to_strong"
RETIRED = ("auction_hunter", "r03_leader_relay", "r09_anti_nuke")
HISTORICAL = "历史旧口径只读归档"
_LEGACY = {
    RESONANCE: "主线分歧弱转强",
    "auction_hunter": "竞价精选",
    "r03_leader_relay": "主线龙头温和接力",
    "r09_anti_nuke": "断板低开防核反抽",
}


def main_labels(tags):
    labels = ["竞价稳健主池"]
    if isinstance(tags, list) and RESONANCE in tags:
        labels.append("弱转强共振")
    return labels


def strategy_fields(row, version, *, bell=False):
    tags = row.get("strategy_tags")
    if not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags):
        tags = []
    result = dict(row)
    if version != "v6":
        labels = [_LEGACY[tag] for tag in tags if tag in _LEGACY]
        if bell:
            labels = ["一字风向标"]
        elif row.get("is_sector_supplement"):
            labels = ["板块领涨补充"]
        return dict(result, strategy_tags=tags, strategy_labels=labels or ["历史竞价"])
    if bell:
        sid, labels = "locked_limit", ["一字风向标"]
    elif row.get("is_sector_supplement"):
        sid, labels = "sector_supplement", ["板块领涨补充"]
    elif row.get("is_observation"):
        if "r09_anti_nuke" in tags:
            sid, labels = "r09_anti_nuke", ["低开观察"]
        else:
            sid, labels = "observation", ["竞价观察"]
    else:
        labels = main_labels(tags)
        keys = ["v6_steady"] + ([RESONANCE] if RESONANCE in tags else [])
        return dict(
            result,
            strategy_id="v6_steady",
            strategy_tags=keys,
            strategy_labels=labels,
            v6_score=row.get("hunter_score"),
        )
    result.pop("v6_score", None)
    return dict(result, strategy_id=sid, strategy_tags=[sid], strategy_labels=labels)


def filter_pool(candidates, version, strategy):
    pool = [strategy_fields(c, version) for c in candidates]
    keys = [*_LEGACY, "v6_steady"] if version == "v6" else list(_LEGACY)
    counts = {"all": len(pool), **{k: sum(k in c["strategy_tags"] for c in pool) for k in keys}}
    if strategy and strategy != "all" and not (version == "v6" and strategy in RETIRED):
        pool = [c for c in pool if strategy in c["strategy_tags"] or c.get("is_sector_supplement")]
    return pool, counts
