"""Public, frozen, independently keyed research exercises. No user inputs or live feeds."""

from __future__ import annotations

from datetime import datetime
from hashlib import sha256
from typing import Literal

from pydantic import AwareDatetime, BaseModel

from app.domains.research.spec import fingerprint
from app.domains.us_options.filings import BUILT_IN, Filing, read_filings

FILE_HASH = "cfd105b13181050bc47a2d52084315a0679be9f3500b42212b851cac07d6760f"
Kind = Literal["fact", "counter", "timing", "gap"]
Verdict = Literal["yes", "no", "unknown"]
Rule = Literal["income", "revenue", "eps", "growth", "profit_faster", "filed", "other"]


class Probe(BaseModel):
    kind: Kind
    text: str
    year: int
    rule: Rule
    threshold: float | None
    expected: Verdict
    evidence: list[int]
    note: str


class Disclosure(BaseModel):
    id: int
    symbol: str
    quarter: int
    fiscal_year: int
    accepted: AwareDatetime
    period_end: str
    revenue: float
    income: float
    eps: float
    link: str


class Exercise(BaseModel):
    title: str
    symbol: str
    cutoff: AwareDatetime
    material: list[Disclosure]
    checks: list[Probe]


class Docket(BaseModel):
    title: str
    version: str
    cases: list[Exercise]


def _source(i: int, f: Filing) -> Disclosure:
    if f.revenue is None or f.net_income is None or f.eps_diluted is None:
        raise ValueError("incomplete exhibit")
    return Disclosure(
        id=i,
        symbol=f.symbol,
        quarter=f.quarter,
        fiscal_year=f.fiscal_year,
        accepted=f.accepted_et,
        period_end=f.period_end.isoformat(),
        revenue=f.revenue / 1_000_000,
        income=f.net_income / 1_000_000,
        eps=f.eps_diluted,
        link=f.root + f.document,
    )


def _p(
    kind: Kind,
    year: int,
    text: str,
    rule: Rule,
    value: float | None,
    expected: Verdict,
    evidence: list[int],
    note: str,
) -> Probe:
    return Probe(
        kind=kind,
        year=year,
        text=text,
        rule=rule,
        threshold=value,
        expected=expected,
        evidence=evidence,
        note=note,
    )


def _case(title: str, symbol: str, cutoff: str, records: tuple[Filing, ...], checks: list[Probe]) -> Exercise:
    instant = datetime.fromisoformat(cutoff)
    relevant = [r for r in records if r.accepted_et <= instant]
    return Exercise(
        title=title,
        symbol=symbol,
        cutoff=instant,
        checks=checks,
        material=[_source(i, f) for i, f in enumerate(relevant, 1)],
    )


def packet() -> Docket:
    # No deployment override here. Any changed archive needs independent review of the answer key.
    path = BUILT_IN.with_name("filings.csv")
    if sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest() != FILE_HASH:
        raise ValueError("review disclosure set")
    records = tuple(reversed(read_filings(path)))
    cases = [
        _case(
            "英伟达 · 营收和利润的同比",
            "NVDA",
            "2026-11-18T12:00:00-05:00",
            records,
            [
                _p(
                    "fact",
                    2027,
                    "2027 财年第三季度营业收入超过 1100 亿美元。",
                    "revenue",
                    110000,
                    "yes",
                    [4],
                    "营收为 115844 百万美元。",
                ),
                _p("fact", 2027, "该季度摊薄每股收益超过 3 美元。", "eps", 3, "no", [4], "每股 2.70 美元。"),
                _p(
                    "counter",
                    2027,
                    "该季度净利润同比增幅超过营业收入同比增幅。",
                    "profit_faster",
                    None,
                    "yes",
                    [2, 4],
                    "同季净利润比值 65287 / 31910，高于收入比值 115844 / 57006。",
                ),
                _p(
                    "timing",
                    2027,
                    "截止时材料已收录 2027 财年第三季度披露。",
                    "filed",
                    None,
                    "yes",
                    [4],
                    "受理时间早于截止时刻。",
                ),
                _p(
                    "gap",
                    2027,
                    "该季度经营现金流也同比增长。",
                    "other",
                    None,
                    "unknown",
                    [],
                    "摘录未包含现金流。",
                ),
            ],
        ),
        _case(
            "苹果 · 对照同一财季",
            "AAPL",
            "2026-11-05T10:00:00-05:00",
            records,
            [
                _p(
                    "fact",
                    2026,
                    "2026 财年第四季度净利润超过 300 亿美元。",
                    "income",
                    30000,
                    "yes",
                    [3],
                    "净利润为 30711 百万美元。",
                ),
                _p("fact", 2026, "该季度摊薄每股收益超过 2 美元。", "eps", 2, "yes", [3], "每股 2.10 美元。"),
                _p(
                    "counter",
                    2026,
                    "该季度营业收入同比增长超过 15%。",
                    "growth",
                    15,
                    "no",
                    [1, 3],
                    "比较 114477 与 102466 百万美元，增幅不到 15%。",
                ),
                _p(
                    "timing",
                    2026,
                    "截止时材料已收录 2026 财年第四季度披露。",
                    "filed",
                    None,
                    "yes",
                    [3],
                    "对应披露于美东 11 月 2 日受理。",
                ),
                _p(
                    "gap",
                    2026,
                    "该季度的毛利率同比提高。",
                    "other",
                    None,
                    "unknown",
                    [],
                    "材料不足以计算毛利率。",
                ),
            ],
        ),
        _case(
            "英伟达 · 受理前一分钟",
            "NVDA",
            "2026-11-17T16:19:51-05:00",
            records,
            [
                _p(
                    "fact",
                    2026,
                    "2026 财年第三季度净利润超过 300 亿美元。",
                    "income",
                    30000,
                    "yes",
                    [2],
                    "只能核对上一财年同季的 31910 百万美元。",
                ),
                _p(
                    "fact",
                    2026,
                    "同一季度营收超过 600 亿美元。",
                    "revenue",
                    60000,
                    "no",
                    [2],
                    "该财季营收为 57006 百万美元。",
                ),
                _p(
                    "counter",
                    2026,
                    "该季度摊薄每股收益超过 2 美元。",
                    "eps",
                    2,
                    "no",
                    [2],
                    "另一家公司的数据不能作为证据。",
                ),
                _p(
                    "timing",
                    2027,
                    "截止时材料已收录 2027 财年第三季度披露。",
                    "filed",
                    None,
                    "no",
                    [],
                    "截止时的清单内尚无该期披露。",
                ),
                _p(
                    "gap",
                    2027,
                    "2027 财年第三季度营收同比增长超过 50%。",
                    "growth",
                    50,
                    "unknown",
                    [],
                    "缺当期报告，不能用旧季代替。",
                ),
            ],
        ),
        _case(
            "苹果 · 财季结束与披露",
            "AAPL",
            "2026-10-31T12:00:00-04:00",
            records,
            [
                _p(
                    "fact",
                    2025,
                    "2025 财年第四季度营收超过 1000 亿美元。",
                    "revenue",
                    100000,
                    "yes",
                    [1],
                    "当季营收为 102466 百万美元。",
                ),
                _p(
                    "fact",
                    2025,
                    "该季度净利润超过 300 亿美元。",
                    "income",
                    30000,
                    "no",
                    [1],
                    "净利润为 27466 百万美元。",
                ),
                _p(
                    "counter",
                    2025,
                    "该季度摊薄每股收益超过 1.80 美元。",
                    "eps",
                    1.8,
                    "yes",
                    [1],
                    "摊薄后为 1.85 美元。",
                ),
                _p(
                    "timing",
                    2026,
                    "截止时材料已收录 2026 财年第四季度披露。",
                    "filed",
                    None,
                    "no",
                    [],
                    "财季结束不代表已经收录报告。",
                ),
                _p(
                    "gap",
                    2026,
                    "2026 财年第四季度净利润超过 300 亿美元。",
                    "income",
                    30000,
                    "unknown",
                    [],
                    "截止时缺该财季的披露。",
                ),
            ],
        ),
    ]
    return Docket(
        title="公开季报 · 同期与时点",
        version=fingerprint([c.model_dump(mode="json") for c in cases]),
        cases=cases,
    )
