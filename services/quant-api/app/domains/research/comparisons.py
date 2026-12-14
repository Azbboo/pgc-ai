"""Pair observed signals for one stock and date. No vote, forecast, or implied consensus."""

from __future__ import annotations

from app.domains.market.pulse_fields import observed
from app.domains.monitor.preferences import Row


def _add(
    pairs: list[Row], q: Row, topic: str, a: float, b: float, left: str, right: str, *, digits: int = 2
) -> None:
    # If a displayed value would round to zero, its direction isn't visible to the reader.
    if round(a, 2) and round(b, digits):
        pairs.append(
            {
                "symbol": q["symbol"],
                "name": q["name"],
                "topic": topic,
                "opposed": (a > 0) != (b > 0),
                "first": left,
                "second": right,
            }
        )


def comparisons(data: Row, roles: list[Row]) -> list[Row]:
    successful = {r["role"] for r in roles if r["facts"]} - set(data["issues"])
    if not data["day"] or "quant" not in successful:
        return []
    pairs: list[Row] = []
    for q in data["quotes"]:
        price = observed(q.get("close"), positive=True)
        if price is None:
            continue

        recent = observed(q.get("change5"))
        average = observed(q.get("ma20"), positive=True)
        deviation = observed((price / average - 1) * 100) if average is not None else None
        if recent is not None and deviation is not None:
            _add(
                pairs,
                q,
                "短线与趋势",
                recent,
                deviation,
                f"五日累计 {recent:+.2f}%",
                f"较二十日均价 {deviation:+.2f}%",
            )

        pct = observed(q.get("pct"))
        if pct is None:
            continue
        change = f"当日涨跌 {pct:+.2f}%"
        flow = observed(q.get("flow"))
        if "capital" in successful and flow is not None:
            _add(pairs, q, "价格与资金", pct, flow, change, f"主力净流入 {flow:+.3f} 亿", digits=3)
        if "industry" in successful:
            # Evidence is ordered by sample count, then sector code.
            peer = next((p for p in data["peers"] if p["symbol"] == q["symbol"]), None)
            mean = observed(peer.get("mean")) if peer else None
            if peer and mean is not None and peer["samples"] >= 2:
                _add(
                    pairs,
                    q,
                    "个股与同业",
                    pct,
                    mean,
                    change,
                    f"{peer['industry']}其余 {peer['samples']} 只均值 {mean:+.2f}%",
                )
    return sorted(pairs, key=lambda pair: not pair["opposed"])
