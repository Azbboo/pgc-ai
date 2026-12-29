"""Both narrative and adjudication must bind the actor, outcome and object."""

import pytest

from tests.test_s66d_r1_grounding import ai, brief, claims

INVALID = [
    ("回购议案未通过", "公司已回购"),
    ("回购进展：截至目前实施数量为0股", "已回购"),
    ("中标结果无效", "公司已中标"),
    ("回购方案获股东大会通过", "已回购"),
    ("回购议案", "回购"),
    ("回购预案", "已回购"),
    ("回购进展", "已回购"),
    ("已回购股份，累计回购0股", "已回购股份"),
    ("回购股份尚未实施", "已回购"),
    ("已回购股份", "已回购"),
    ("回购", "回购"),
    ("中标项目5亿元", "公司已中标"),
    ("中标结果被否决", "已中标"),
    ("未回购股份", "公司已回购"),
    ("已中标项目5亿元，后被宣布无效", "中标5亿元"),
    ("中标项目5亿元，未通过复核", "中标5亿元"),
    ("回购进展，实际已回购0.00万股", "已回购"),
    ("拟回购股份", "已回购股份"),
    ("回购股份已终止", "公司已回购"),
    ("中标项目预算5亿元", "中标5亿元"),
]
UNSOURCED = [
    "公司已扭亏为盈",
    "净利润翻倍",
    "业绩大增",
    "盈利同比大幅提升",
    "国家已出台专项补贴",
    "获国家专项资金扶持",
    "地方出台扶持政策",
    "获得政府补助",
    "政策利好",
    "请买入",
    "建议在开盘后买入",
    "推荐买入",
    "逢低吸纳",
    "逢低买入",
    "建议回落后分批加仓",
    "若明日高开请立刻卖出",
    "开盘后建议跟进",
    "建议，逢低吸筹",
    "请在开盘后建仓",
    "回踩后上车",
    "明天开盘即可介入",
    "回调时可考虑低吸",
    "主线走强，买入",
    "建议买进",
    "立即减仓",
    "建议逢低分批介入",
    "现在就买",
    "建议买入并持有",
]
VALID = [
    ("中标项目5亿元", "中标5亿元"),
    ("中标300万美元", "中标300万美元"),
    ("已回购股份", "公司已回购股份"),
    ("累计回购100万股", "累计回购100万股"),
    ("", "数据日期2026-12-29，主线分歧"),
    ("", "尾盘承接有所改善，次日留意分歧后的换手"),
    ("", "主力净流入0.60亿元"),
    ("", "主线仍有分歧，建议观察回踩时的量能与承接"),
    ("", "买盘有所回流，留意卖压能否缓解"),
    ("", "关注政策动向，等待业绩验证"),
    ("", "明日关注接力意愿，尾盘买盘仍有分歧"),
]


@pytest.mark.parametrize("chain", ["brief", "judge"])
@pytest.mark.parametrize("origin,text", INVALID + [("", t) for t in UNSOURCED] + VALID)
def test_a1_both_chains(chain, origin, text):
    m, raw = claims(origin, text)
    expected = (origin, text) in VALID
    if chain == "brief":
        accepted = brief(m, text) == text
    else:
        try:
            accepted = ai.validate(raw, m)["status"] == "COMPLETED"
        except ValueError:
            accepted = False
    assert accepted is expected


@pytest.mark.parametrize(
    "origin", ["回购", "回购议案未通过", "回购进展：截至目前实施数量为0股", "中标结果无效", "拟回购"]
)
def test_a1_hard_event_cannot_hide_behind_neutral_text(origin):
    m, raw = claims(origin, "留意尾盘分歧")
    with pytest.raises(ValueError):
        ai.validate(raw, m)
