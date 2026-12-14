"""Failure-inclusive grading. Only enumerated choices and numeric citations survive."""

from __future__ import annotations

from statistics import median
from typing import Annotated, Literal, Self

from pydantic import BaseModel, Field, model_validator

from app.domains.strategy.experiments import Input

from .suite import Docket, Exercise, Verdict

Issue = Literal[
    "no_response", "format", "permission", "budget", "changed", "timeout", "cancelled", "expired", "service"
]


class Judgment(Input):
    number: int = Field(ge=1, le=32)
    verdict: Verdict
    citations: list[Annotated[int, Field(ge=1, le=1000)]] = Field(max_length=10)


class Answers(Input):
    items: list[Judgment] = Field(max_length=32)

    @model_validator(mode="after")
    def unique(self) -> Self:
        if len({q.number for q in self.items}) != len(self.items):
            raise ValueError("repeated answer")
        return self


class CheckResult(BaseModel):
    response: Judgment | None
    correct: bool
    traceable: bool


class RoundResult(BaseModel):
    case: int
    method: int
    issue: Issue | None
    elapsed_ms: float | None
    cost: float | None
    details: list[CheckResult]


class QualityScore(BaseModel):
    processed: int
    failed: int
    total: int
    correct: int
    all_facts: int
    facts: int
    needs_citations: int
    cited: int
    counters: int
    timely: int
    gaps: int
    omitted: int
    unexpected: int
    priced: int
    cost: float | None
    median_ms: float | None


def grade(
    packet: Docket,
    case: int,
    method: int,
    *,
    response: Answers | None = None,
    issue: Issue | None = None,
    elapsed_ms: float | None = None,
    cost: float | None = None,
) -> RoundResult:
    checks = packet.cases[case].checks
    returned = {a.number: a for a in response.items} if response and not issue else {}
    if not returned or max(returned) > len(checks):
        issue = issue or "format"
        returned = {}
    details = []
    for i, p in enumerate(checks, 1):
        a = returned.get(i)
        details.append(
            CheckResult(
                response=a,
                correct=bool(a and a.verdict == p.expected),
                traceable=bool(a and sorted(a.citations) == p.evidence),
            )
        )
    return RoundResult(
        case=case, method=method, issue=issue, elapsed_ms=elapsed_ms, cost=cost, details=details
    )


def summarize(packet: Docket, results: list[RoundResult], side: int) -> QualityScore:
    rows = [r for r in results if r.method == side]
    pairs = [(q, d) for r in rows for q, d in zip(packet.cases[r.case].checks, r.details, strict=True)]
    prices = [r.cost for r in rows if r.cost is not None]
    times = [r.elapsed_ms for r in rows if r.elapsed_ms is not None]
    return QualityScore(
        processed=len(rows),
        failed=sum(bool(r.issue) for r in rows),
        total=len(pairs),
        correct=sum(d.correct for _, d in pairs),
        all_facts=sum(q.kind == "fact" for q, d in pairs),
        facts=sum(q.kind == "fact" and d.correct for q, d in pairs),
        needs_citations=sum(bool(q.evidence) for q, _ in pairs),
        cited=sum(bool(q.evidence) and d.traceable for q, d in pairs),
        counters=sum(q.kind == "counter" and d.correct and d.traceable for q, d in pairs),
        timely=sum(q.kind == "timing" and d.correct and d.traceable for q, d in pairs),
        gaps=sum(q.kind == "gap" and d.correct and d.traceable for q, d in pairs),
        omitted=sum(d.response is None for _, d in pairs),
        unexpected=sum(not q.evidence and d.response is not None and not d.traceable for q, d in pairs),
        priced=len(prices),
        cost=round(sum(prices), 6) if prices else None,
        median_ms=round(median(times), 3) if times else None,
    )


def rules(case: Exercise, comparative: bool) -> Answers:
    """Deterministic baselines use structured predicates only, never the grading key."""
    filings = {
        r.fiscal_year: r for r in case.material if r.symbol == case.symbol and r.accepted <= case.cutoff
    }
    items = []
    for i, q in enumerate(case.checks, 1):
        current = filings.get(q.year)
        previous = filings.get(q.year - 1)
        result, sources = None, []
        if q.rule == "filed":
            result = current is not None
            if current:
                sources = [current.id]
        elif current and q.rule in ("revenue", "income", "eps") and q.threshold is not None:
            result = getattr(current, q.rule) > q.threshold
            sources = [current.id]
        elif (
            comparative
            and current
            and previous
            and current.quarter == previous.quarter
            and previous.revenue > 0
        ):
            growth = current.revenue / previous.revenue
            if q.rule == "growth" and q.threshold is not None:
                result = (growth - 1) * 100 > q.threshold
            if q.rule == "profit_faster" and previous.income > 0:
                result = current.income / previous.income > growth
            if result is not None:
                sources = [previous.id, current.id]
        items.append(
            Judgment(
                number=i,
                verdict="unknown" if result is None else "yes" if result else "no",
                citations=sources,
            )
        )
    return Answers(items=items)
