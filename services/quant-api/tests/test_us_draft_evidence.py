from datetime import datetime, timedelta

import pytest
from fastapi import HTTPException

from app.domains.copilot.us_copilot_service import _quant_analyze_fallback
from app.domains.copilot.us_drafts import priceable, quant_strategy_draft, reprice
from app.domains.copilot.us_options_context import _compute_252d_ivr
from app.domains.us_options.observations import NY


def market():
    expiry = datetime.now(NY).date() + timedelta(days=30)
    call = dict(
        underlying="NVDA",
        occ_symbol=f"O:NVDA{expiry:%y%m%d}C00145000",
        contract_type="call",
        strike=145,
        expiration=expiry.isoformat(),
        iv=0.3,
        mid=4.5,
    )
    return dict(
        underlying="NVDA",
        spot_price=144,
        expiration=expiry.isoformat(),
        source_mode="historical",
        is_delayed=True,
        trade_date=(expiry - timedelta(days=32)).isoformat(),
        calls=[call],
        puts=[],
    )


def test_missing_inputs_stop_auto_pricing():
    snapshot = market()
    for key in ("iv", "mid", "strike"):
        with pytest.raises(HTTPException):
            priceable(dict(snapshot, calls=[{**snapshot["calls"][0], key: None}]), "NVDA")
    with pytest.raises(HTTPException):
        priceable(dict(snapshot, spot_price=0), "NVDA")
    assert _compute_252d_ivr(None, "NVDA") == (None, 0, None)
    text = _quant_analyze_fallback({"underlying": "NVDA"}, "")
    assert "样本不足" in text and "50.0%" not in text and "待核" in text


def test_reprice_model_suggestions_before_exposing_amounts():
    market_data = market()
    values = priceable(market_data, "NVDA")
    ctx = {"underlying": "NVDA"}
    draft = quant_strategy_draft(ctx, market_data, "看涨", 500, "规则")
    candidate = draft.model_copy(deep=True)
    candidate.legs[0].iv = 0.99
    candidate.legs[0].entry_price = 0.01
    candidate.max_loss_usd = 0
    repriced = reprice(candidate, values, 500)
    assert repriced.legs[0].entry_price == 4.5 and repriced.legs[0].iv == 0.3
    assert repriced.max_loss_usd == 450 and repriced.max_profit_usd is None
    assert repriced.source_mode == "historical" and "历史快照" in repriced.rationale
    assert reprice(candidate, values, 400) is None
    candidate.legs[0].side = "SELL"
    assert reprice(candidate, values, None) is None
    candidate.legs[0].strike = 144
    assert reprice(candidate, values, None) is None
