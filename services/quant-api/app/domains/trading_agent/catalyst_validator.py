"""Narrative checks share the same frozen public facts as the focus judge."""

from collections import defaultdict

from .catalyst_subjects import directory
from .fact_grounded_validator import check_text, compact, identity


def _build_pick_guards(db, picks, catalysts, *, frozen=None, trade_date=None):
    names = defaultdict(set)
    source = frozen["names"] if frozen is not None else directory(db)[1]
    for alias, syms in source.items():
        names[compact(alias)].update(syms)
    indexed = {c["catalyst_id"]: c for c in catalysts if c.get("catalyst_id")}
    guards = {}
    for pick in picks:
        sym = pick["symbol"]
        name = compact(pick.get("name"))
        if name:
            names[name].add(sym)
        facts = pick["quant_facts"]
        cat = indexed.get(pick.get("catalyst_id"), {}) if facts.get("has_catalyst_resonance") else {}
        ids = set(cat.get("evidence_item_ids") or ())
        linked = cat.get("catalyst_scope") == "ENTITY" and set(cat.get("candidate_symbols") or ()) == {sym}
        events = [e for e in (frozen or {}).get("events", {}).get(sym, []) if linked and e["evidence_id"] in ids]
        levels = {k: pick.get(k) for k in ("strike_low", "strike_high", "stop_price", "target_price")}
        guards[sym] = dict(
            symbol=sym,
            trade_date=(frozen or {}).get("trade_date") or trade_date,
            name=name,
            names=names,
            ids=ids,
            events=events,
            capital=facts.get("capital_camps") or {},
            facts={**facts, **levels},
        )
    return guards


def _narrative_ok(text, guard, *, linked=False):
    return not check_text(text, guard, linked=linked)


def _section_ok(text, guards, names=None, trade_date=None):
    if not text:
        return True
    names = names or (next(iter(guards.values()))["names"] if guards else {})
    ids = identity(text, names)
    if len(ids) > 1 or ids - guards.keys():
        return False
    guard = guards[next(iter(ids))] if ids else {"names": names, "trade_date": trade_date or next(iter(guards.values()), {}).get("trade_date")}
    return not check_text(text, guard)
