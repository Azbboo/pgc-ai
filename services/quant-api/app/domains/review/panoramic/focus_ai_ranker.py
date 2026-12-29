"""Each stock can propose once to its target, then once to its original tier."""

from collections import deque

TIERS = "ABC"


def candidates(facts, policy):
    result = []
    for tier in TIERS:
        pool = [f for f in facts.values() if f.get("lanes") and f["lanes"][0][0] == tier]

        def order(f):
            lane = f["lanes"][0]
            strength = {
                "A1": sum(f["institutional_days"]) if lane == "A1" else None,
                "A2": f.get("raw_total_wan"),
                "A3": f.get("raw_total_wan"),
                "B1": f.get("amount_yi"),
                "B2": (f.get("latent") or {}).get("latent_score"),
                "B3": (f.get("trend") or {}).get("score"),
                "C": f.get("pct_chg"),
            }.get(lane)
            return lane, lane == "B2" and f["latent"].get("source") != "SUBTHEME_18", -(strength or 0), f["symbol"]

        if not policy[tier]:
            continue
        for i, f in enumerate(sorted(pool, key=order)[: policy[tier] + 2], 1):
            result.append(
                dict(
                    symbol=f["symbol"],
                    name=f["name"],
                    quant_tier=tier,
                    quant_rank=i,
                    eligible_tiers=sorted({lane[0] for lane in f["lanes"]}),
                    source_codes=f["lanes"],
                    mainline_tag=f.get("mainline_tag", ""),
                    quant_facts=f,
                )
            )
    return result


def allocate(pool, policy, decisions=None):
    by_symbol = {f["symbol"]: f for f in pool}
    if len(by_symbol) != len(pool) or len(pool) > 18:
        raise ValueError("DUPLICATE_POOL")
    if decisions is not None and (len(decisions) != len(pool) or {d["symbol"] for d in decisions} != by_symbol.keys()):
        raise ValueError("POOL_MISMATCH")
    choices = {d["symbol"]: d for d in decisions or ()}
    slots = {tier: [] for tier in TIERS}
    rows = {}
    pending = deque()
    for stock in sorted(pool, key=lambda f: (f["quant_tier"], f["quant_rank"], f["symbol"])):
        symbol = stock["symbol"]
        original = stock["quant_tier"]
        facts = stock["quant_facts"]
        if facts.get("hard") or original not in stock["eligible_tiers"] or not policy[original]:
            raise ValueError("INELIGIBLE_POOL")
        decision = choices.get(symbol, {})
        action = decision.get("ai_verdict")
        target = decision.get("requested_tier")
        row = {
            **stock,
            **decision,
            "final_tier": "RESERVE",
            "final_rank": None,
            "model_decision_code": decision.get("decision_code"),
        }
        rows[symbol] = row
        if action == "REJECT":
            if target is not None:
                raise ValueError("REJECT_TARGET")
            row["final_tier"] = "REJECTED"
            continue
        if decisions is None:
            target = original
        if target not in slots or action not in (None, "PROMOTE", "DEMOTE", "KEEP"):
            raise ValueError("BAD_TARGET")
        move = TIERS.index(target) - TIERS.index(original)
        if (action == "KEEP" and move) or (
            abs(move) > 1
            or (move < 0 and action != "PROMOTE")
            or (move > 0 and action != "DEMOTE")
            or (facts.get("soft") and action == "PROMOTE")
        ):
            raise ValueError("ILLEGAL_MOVE")
        if target not in stock["eligible_tiers"] or not policy[target]:
            row["decision_code"] = "TARGET_INELIGIBLE_FALLBACK"
            target = original
        pending.append((symbol, target))

    def priority(symbol, tier):
        row = rows[symbol]
        if tier != row["quant_tier"] or row.get("ai_verdict") == "PROMOTE":
            group = 0
        else:
            group = 2 if row.get("ai_verdict") == "DEMOTE" else 1
        return group, row["quant_rank"], symbol

    while pending:
        sym, tier = pending.popleft()
        held = slots[tier]
        held.append(sym)
        held.sort(key=lambda s, t=tier: priority(s, t))
        if len(held) > policy[tier]:
            displaced = rows[held.pop()]
            if displaced["quant_tier"] != tier:
                displaced["decision_code"] = "TARGET_FULL_FALLBACK"
                pending.append((displaced["symbol"], displaced["quant_tier"]))
    for tier, held in slots.items():
        for rank, sym in enumerate(held, 1):
            rows[sym].update(final_tier=tier, final_rank=rank)
    return list(rows.values())


def validate_publication(pool, policy, rows, hard, *, accepted):
    expected = {f["symbol"]: f for f in pool}
    if len(rows) != len(expected) or {r["symbol"] for r in rows} != expected.keys() or len(rows) > 18:
        raise ValueError("DETAIL_COUNT")
    for r in rows:
        original = expected[r["symbol"]]
        tier = r["final_tier"]
        if (
            r["symbol"] in hard
            or original["quant_tier"] != r["quant_tier"]
            or r["quant_rank"] != original["quant_rank"]
        ):
            raise ValueError("SOURCE_MISMATCH")
        if (
            r["quant_facts"] != original["quant_facts"]
            or r["source_codes"] != original["source_codes"]
            or r["eligible_tiers"] != original["eligible_tiers"]
            or original["quant_facts"].get("hard")
        ):
            raise ValueError("FACT_MISMATCH")
        if tier in TIERS and tier not in original["eligible_tiers"]:
            raise ValueError("TIER_MISMATCH")
        if bool(r.get("ai_verdict")) != accepted or (
            not accepted and (r.get("mainline_role") or r.get("catalyst_grade"))
        ):
            raise ValueError("UNVERIFIED_VERDICT")
    for tier in TIERS:
        ranks = sorted(r["final_rank"] for r in rows if r["final_tier"] == tier)
        if ranks != list(range(1, len(ranks) + 1)) or len(ranks) > policy[tier]:
            raise ValueError("RANK_OR_CAP")
