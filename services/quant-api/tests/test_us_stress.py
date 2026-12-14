from copy import deepcopy

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.domains.us_options.stress import StressRequest, compare

call = dict(
    occ_symbol="O:NVDA270115C00145000", side="BUY", contracts=1, entry_price=4.5, iv=0.3, basis="chain"
)
short = dict(call, occ_symbol="O:NVDA270115C00150000", side="SELL", entry_price=2)
params = dict(
    version="v1",
    underlying="NVDA",
    valuation_date="2027-01-12",
    spot=150,
    snapshot_id="one",
    source_label="试算",
    fee_per_contract=0.5,
    slippage_per_share=0.01,
    rate_pct=4.5,
    candidates=[dict(name="看涨", legs=[call]), dict(name="价差", legs=[call, short])],
    shocks=[
        dict(name="到期", move_pct=0, iv_points=0, days=3),
        dict(name="波动收缩", move_pct=3, iv_points=-60, days=1),
        dict(name="宏观", move_pct=-10, iv_points=10, days=5),
    ],
)


def test_equal_basis_costs_dte_and_replay():
    original = deepcopy(params)
    report = compare(StressRequest.model_validate(params))
    assert params == original
    assert report == compare(StressRequest.model_validate_json(report.inputs.model_dump_json()))
    a, b = report.results
    assert a.max_profit is None and a.max_loss == 453 and a.roundtrip_cost == 3
    assert a.points[0].pnl == 47
    assert b.max_profit == 244 and b.max_loss == 256 and b.points[0].pnl == 244
    assert b.points[1].pnl is None and "波动率" in b.points[1].reason
    assert b.points[2].pnl is None and "到期日" in b.points[2].reason


def test_calendar_and_mismatch():
    req = deepcopy(params)
    req["candidates"][1]["legs"][1] = dict(short, occ_symbol="O:NVDA270122C00150000")
    b = compare(StressRequest.model_validate(req)).results[1]
    assert b.mixed_expiry and b.max_profit is None and b.max_loss is None and b.points[0].pnl is not None
    req["candidates"][1]["legs"][0] = dict(call, entry_price=10.0)
    with pytest.raises(ValidationError):
        StressRequest.model_validate(req)
    req["candidates"][1]["legs"][0] = dict(call, occ_symbol="O:TSLA270122C00150000")
    with pytest.raises(HTTPException):
        compare(StressRequest.model_validate(req))


@pytest.mark.parametrize(
    "change",
    [
        {"fee_per_contract": -0.01},
        {"spot": 0},
        {"rate_pct": float("inf")},
        {"snapshot_id": ""},
        {"candidates": []},
        {"shocks": [dict(name="空", move_pct=-100, iv_points=5, days=1)]},
    ],
)
def test_bad_inputs(change):
    with pytest.raises(ValidationError):
        StressRequest.model_validate({**params, **change})
