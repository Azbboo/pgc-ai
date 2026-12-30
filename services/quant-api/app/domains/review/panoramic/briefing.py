"""One seat pipeline and one text summary for both review paths."""
from __future__ import annotations

from app.domains.market.industry_history import industries_at
from app.domains.review.panoramic.capital_camps import build_capital_camps, stock_flows
from app.domains.review.panoramic.dragon_tiger import _build_dragon_tiger_section
from app.domains.review.panoramic.flow_map import _build_flow_map
from app.domains.review.panoramic.focus_watchlist import build_focus_watchlist
from app.domains.review.panoramic.lhb_loader import (
    Row,
    local_lhb,
    read_batch,
    selected,
    verified_feed,
    verified_symbols,
)
from app.domains.review.panoramic.metadata import ReviewMetadata, review_metadata
from app.storage.duckdb_client import DuckDBClient


def _representative_traps(ranked: list[Row]) -> list[Row]:
    """Keep the largest case of each observed risk, then fill by amount."""
    leaders: dict[str, int] = {}
    for index, row in enumerate(ranked):
        leaders.setdefault(row["trap_type"], index)
    priority = set(leaders.values())
    order = sorted(range(len(ranked)), key=lambda i: i not in priority)
    return [ranked[i] for i in sorted(order[:8])]


def briefing_sections(
    db: DuckDBClient, target_td: str, *, mainlines: list[Row], mem_map: dict[str, list[str]],
    dir_map: dict[str, Row], snap_by_sym: dict[str, Row], sealed: dict[str, Row], stage_key: str,
    space_dragons: list[Row], broken_board_watch: list[Row], broken_boards: list[Row],
    limit_downs_and_nukes: list[Row], deep_retrace_traps: list[Row],
    metadata: ReviewMetadata | None = None, industries: dict[str, str] | None = None,
    lhb_stocks: list[Row] | None = None, lhb_seats: list[Row] | None = None,
    hm_entries: list[tuple[str, str, str]] | None = None, state=None,capture=None,
) -> Row:
    if industries is None:
        industries = industries_at(db, target_td)
    stocks, seats = selected(lhb_stocks or [], target_td), selected(lhb_seats or [], target_td)
    if not stocks or not seats:
        hm_entries = []
        stocks, seats = local_lhb(db, target_td, industries=industries)
        verified = verified_symbols(*read_batch(db, target_td)) & verified_feed(stocks, seats, archived=True)
    else:
        verified = verified_feed(stocks, seats)
    metadata = metadata or review_metadata(db, target_td)
    alias_rows = metadata.alias_rows
    detail = _build_dragon_tiger_section(
        target_td, stocks, seats, hm_entries or [], dir_map, alias_rows,
        industries=industries, untrimmed=True, aliases_available=metadata.aliases_available,
    )
    flows = stock_flows(detail["listed_stocks"])
    for symbol, flow in flows.items():
        flow["seats_verified"] = metadata.aliases_available and symbol in verified
    camps = build_capital_camps(
        db, target_td, flows, metadata.prior_aliases, mainlines, mem_map, dir_map, snap_by_sym,
        aliases_available=metadata.aliases_available,
    )
    focus = build_focus_watchlist(
        db, target_td, capital_camps=camps, flows=flows, versions=metadata.versions, stage_key=stage_key, mainlines=mainlines,
        space_dragons=space_dragons, snap_by_sym=snap_by_sym, dir_map=dir_map, sealed=sealed,
        broken_board_watch=broken_board_watch,state=state,capture=capture, noodle_warnings=dict(
            broken_boards=broken_boards, limit_downs_and_nukes=limit_downs_and_nukes,
            deep_retrace_traps=deep_retrace_traps,
        ),
    )
    # Display caps must never feed the sums, multi-day scanner or veto list.
    camps["capital_traps"] = _representative_traps(camps["capital_traps"])
    for row in detail["listed_stocks"]:
        for side in ("buy_seats", "sell_seats"):
            row[side] = row[side][:5]
    return dict(capital_camps=camps, focus_watchlist=focus, dragon_tiger=detail,
                flow_map=_build_flow_map(target_td, detail, mainlines, mem_map))


def compact_camps(section: Row) -> Row:
    if not section:
        return {}
    summary = {k: section.get(k) for k in ("data_date", "has_lhb_data", "dominant_style", "dominant_summary")}
    summary["camps"] = [{k: item.get(k) for k in ("camp_key", "camp_label", "net_yi")}
                        for item in section.get("camps", [])]
    for key in ("multi_day_accumulations", "resonance_locks", "capital_traps"):
        summary[key] = section.get(key) or []
    return summary


def capital_lines(camps: Row) -> list[str]:
    if not camps.get("has_lhb_data"):
        return ["当日龙虎榜席位尚未归档（盘后 17:15 左右更新）"]
    amounts = "，".join(f"{c['camp_label']} {c['net_yi']:+.2f} 亿" for c in camps["camps"])
    lines = [f"{camps.get('dominant_style') or '龙虎榜'} · 净额 {amounts}"]
    for key, label in (("multi_day_accumulations", "3 日连买"), ("resonance_locks", "机构游资共振"), ("capital_traps", "资金排雷")):
        rows = camps.get(key) or []
        names = "；".join(f"{r['name']}（{r['evidence']}）" for r in rows)
        lines.append(f"{label}　{names or '当日暂无符合条件的样本'}")
    return lines


def focus_lines(focus: Row) -> list[str]:
    lines = [focus["summary"]["emotion_stance"]]
    for key, label in (("tier_a", "A 合力核心"), ("tier_b", "B 趋势低吸"), ("tier_c", "C 竞价弱转强"), ("avoid_zone", "避雷区 · 明日禁止接力")):
        lines.append(label if focus[key] else label + "　暂无符合条件的标的")
        for row in focus[key]:
            evidence = row.get("reason") or row.get("evidence")
            anchor = row.get("watch_anchor", "")
            lines.append(f"  - {row['name']}（{row['code']}）{evidence} {anchor}　{row['risk_line']}")
    return lines
