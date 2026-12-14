"""Cross-checks use verified observations only, even if one role's source is down."""

import pytest

from app.domains.research import evidence, queue, workspace
from app.domains.research.comparisons import comparisons
from tests.test_research_jobs import OWNER, ROOT, STOCK, A, authorize, proposal
from tests.test_research_jobs import desk as desk

ROLES = [{"role": k, "facts": ["资料"]} for k in ["quant", "capital", "industry"]]


def test_comparisons_keep_both_sides_and_show_disagreement_first():
    row = dict(symbol=STOCK, name="甲", close=11, pct=-1, change5=3, ma20=10, flow=0.5)
    peer = dict(symbol=STOCK, industry="材料", samples=3, mean=-0.5)
    data = dict(day="2025-06-05", issues=[], quotes=[row], peers=[peer])
    pairs = comparisons(data, ROLES)
    assert [(r["topic"], r["opposed"]) for r in pairs] == [
        ("价格与资金", True),
        ("短线与趋势", False),
        ("个股与同业", False),
    ]
    assert pairs[0]["first"] == "当日涨跌 -1.00%" and pairs[0]["second"] == "主力净流入 +0.500 亿"
    assert pairs[1]["second"].endswith("+10.00%")
    assert len(comparisons(data, ROLES[:1])) == 1
    row["close"] = 10
    row["flow"] = 0.000001
    peer["samples"] = 1
    assert not comparisons(data, ROLES)
    row["close"] = None
    row["flow"] = 1
    assert not comparisons(data, ROLES)


@pytest.mark.parametrize(
    ("reader", "missing"), [("_valuations", "company"), ("_flows", "capital"), ("_quotes", "quant")]
)
def test_optional_readers_cannot_erase_the_confirmed_scope(monkeypatch, desk, reader, missing):
    db, _, client, _ = desk

    def unavailable(*args):
        raise RuntimeError("fixture offline")

    monkeypatch.setattr(evidence, reader, unavailable)
    body = proposal()
    body["scope"].update(to_day="2025-06-05")
    estimate = client.post(ROOT + "/estimate", json=body).json()
    assert [q["symbol"] for q in estimate["symbols"]] == [STOCK]
    assert estimate["covered"] == int(missing != "quant")
    assert estimate["issues"] == [missing]
    authorize(client, body)
    assert queue.run_once(db)
    report = workspace.report(db, OWNER, A)
    role = next(r for r in report["analysis"]["roles"] if r["role"] == missing)
    assert "本次未完成读取，需补查。" in role["gaps"]
    if missing == "quant":
        assert not report["analysis"]["comparisons"]
    else:
        stock = report["evidence"]["quotes"][0]
        assert stock["close"] == 100
        assert stock["flow"] == (-3 if missing == "company" else None)
