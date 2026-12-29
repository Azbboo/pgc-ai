"""A published version is independently checked even on a local or shared cache hit."""

import json
import logging
from datetime import UTC

from app.domains.market import sessions

from .assembler import _assemble_final_payload
from .capital_camps import CAMPS, _card, _dominant
from .diffusion_map import build_diffusion_map
from .dragon_tiger import _build_dragon_tiger_section
from .evidence import classify_days
from .flow_map import _build_flow_map
from .focus_ai_ranker import allocate, validate_publication
from .focus_ai_store import PROMPT, RULES, details, digest, find, iso
from .focus_qualification import cutoff, quota_policy
from .focus_watchlist import render_focus


class ArchiveError(ValueError):
    """Only stable, non-sensitive audit codes leave the archive boundary."""


def read_archive(db, head):
    try:
        run = find(db, head["run_id"])
        if not run:
            raise ArchiveError("ARCHIVE_INCOMPLETE")
        m = json.loads(run["input_manifest_json"])
        if (
            run["ruleset_version"] != RULES
            or m.get("rules") != RULES
            or m["prompt"] != PROMPT
            or run["prompt_version"] != PROMPT
            or str(run["trade_date"]) != m["trade_date"]
            or m["review"]["trade_date"] != m["trade_date"]
        ):
            raise ArchiveError("ARCHIVE_CHANGED")
        if (
            digest(m) != head["input_digest"]
            or run["input_digest"] != head["input_digest"]
            or json.loads(run["risk_snapshot_json"]) != m["base"]
        ):
            raise ArchiveError("ARCHIVE_DIGEST")
        rows = details(db, run["run_id"])
        if (
            len(rows) != head["candidate_count"]
            or len(rows) != len(m["pool"])
            or sum(r["final_tier"] in ("A", "B", "C") for r in rows) != head["selected_count"]
        ):
            raise ArchiveError("ARCHIVE_INCOMPLETE")
        for r in rows:
            r["quant_facts"].pop("model_decision_code", None)
        validate_publication(
            m["pool"],
            m["base"]["quota_policy"],
            rows,
            m["base"]["hard_blocked_symbols"],
            accepted=bool(rows) and run["status"] == "COMPLETED" and run["kind"] != "REPLAY",
        )
        return run, m, rows
    except ArchiveError:
        raise
    except Exception as exc:
        raise ArchiveError("ARCHIVE_INVALID") from exc


def project_replay(db, head):
    """A finished offline job can outlive the rules that produced its result."""
    try:
        run, manifest, rows = read_archive(db, head)
        base = manifest["base"]
        if (
            run["kind"] != "REPLAY"
            or run["published_at"] is not None
            or run["call_started_at"] is not None
            or base.get("risk_version") != 2
        ):
            raise ArchiveError("ARCHIVE_INVALID")
        # REPLAY has no model decisions. Its ranks must be reproducible solely
        # from the verified manifest, never from live market data.
        expected = allocate(manifest["pool"], base["quota_policy"])
        if {r["symbol"]: (r["final_tier"], r["final_rank"]) for r in expected} != {
            r["symbol"]: (r["final_tier"], r["final_rank"]) for r in rows
        }:
            raise ArchiveError("ARCHIVE_INVALID")
        return render_focus(base | {"risk_status": "READY"}, expected, public=True)
    except (ArchiveError, KeyError, TypeError, ValueError, IndexError, StopIteration) as exc:
        code = str(exc) if isinstance(exc, ArchiveError) else "ARCHIVE_INVALID"
        focus = _unavailable(str(head["trade_date"]), True, "UNAVAILABLE", code)["focus_watchlist"]
        focus["ai_judge"]["note"] = (
            "回放规则已更新，原批次结果不可用。"
            if code == "ARCHIVE_CHANGED"
            else "回放归档核验未通过，原批次结果不可用。"
        )
        return focus


def _unavailable(day, public, reason, code=None):
    if code:
        logging.getLogger(__name__).warning("focus archive unavailable day=%s code=%s", day, code)
    detail = _build_dragon_tiger_section(day, [], [], [], {})
    detail.update(board_stats=detail["summary_stats"], summary=detail["summary_stats"])
    cards = [_card(k, {}, {}) for k in CAMPS]
    style, note = _dominant(cards, False)
    camps = dict(
        data_date=day,
        has_lhb_data=False,
        has_etf_flow=False,
        camps=cards,
        dominant_style=style,
        dominant_summary=note,
        stock_net_wan={},
        stock_signals={},
        multi_day_accumulations=[],
        resonance_locks=[],
        sector_money_resonance=[],
        capital_traps=[],
    )
    base = dict(
        avoid_zone=[],
        risk_version=2,
        risk_status="UNAVAILABLE",
        hard_blocked_symbols=[],
        soft_warning_symbols=[],
        blocked_symbols=[],
        quota_policy=quota_policy("unknown", "UNKNOWN", False),
    )
    focus = render_focus(base, [])
    if public:
        focus["ai_judge"] = dict(
            status=reason,
            empty_reason=reason,
            candidate_count=None,
            rejected_count=None,
            model_invoked=False,
            cutoff_at=iso(cutoff(day)),
            note="收盘资料尚未核齐，暂停筛选。"
            if reason == "NOT_PUBLISHED"
            else "该时点没有可核实的收盘归档。",
        )
    data = _assemble_final_payload(
        target_td=day,
        quote_td=day,
        **classify_days([], day, [], local=True),
        mainlines=[],
        space_dragons=[],
        yesterday_high_feedback=[],
        ladder_gaps=[],
        gap_alert="",
        capital_camps=camps,
        focus_watchlist=focus,
        dragon_tiger=detail,
        flow_map=_build_flow_map(day, detail, [], {}),
        diffusion_map=build_diffusion_map(
            target_td=day,
            mainlines=[],
            all_themes_today=[],
            theme_10d_stats={},
            mem_map={},
            snap_by_sym={},
            zt_by_sym={},
        ),
        broken_boards=[],
        limit_downs_and_nukes=[],
        deep_retrace_traps=[],
    )
    data["noodle_warnings"]["loss_summary"] = "风险清单暂无法核验。"
    data["play_script"]["full_review_text"] = "收盘归档暂不可用，暂停筛选及风险判断。"
    return data


def project_archive(head, archive, *, public, current=None):
    from .assembler import replace_focus

    run, manifest, original = archive
    rows = [dict(r) for r in original]
    invoked = run["call_started_at"] is not None
    rejected = sum(r["final_tier"] == "REJECTED" for r in original)
    base = manifest["base"] | {"risk_status": "READY"}
    stale = False
    if current is not None:
        latest = current["focus_watchlist"]
        banned = set(latest["hard_blocked_symbols"])
        soft = set(latest["soft_warning_symbols"])
        for r in rows:
            s = r["symbol"]
            tier = r["final_tier"]
            if tier in ("A", "B", "C") and (s in banned or (s in soft and tier in ("A", "B"))):
                r.update(final_tier="RESERVE", final_rank=None)
                stale = True
        hard = sorted(banned | set(base["hard_blocked_symbols"]))
        soft = sorted((soft | set(base["soft_warning_symbols"])) - set(hard))
        base.update(hard_blocked_symbols=hard, soft_warning_symbols=soft, blocked_symbols=sorted(hard + soft))
    focus = render_focus(base, rows, public=public)
    if public:
        reason = None
        if not any(focus[key] for key in ("tier_a", "tier_b", "tier_c")):
            if stale:
                reason = "RISK_TIGHTENED"
            elif not invoked or not original:
                reason = "RULE_EMPTY"
            elif rejected == len(original):
                reason = "MODEL_ALL_REJECTED"
        focus["ai_judge"] = dict(
            empty_reason=reason,
            candidate_count=len(original),
            rejected_count=rejected,
            run_id=head["run_id"],
            kind=head["kind"],
            published_at=iso(head["published_at"]),
            status=head["status"],
            stale=stale,
            as_of_cutoff_cn=head["cutoff_at"].replace(tzinfo=UTC).astimezone(sessions.CN).isoformat(),
            observed_at=manifest["observed_at"],
            cutoff_at=iso(head["cutoff_at"]),
            model_invoked=invoked,
            model_used="收盘联合研判" if run["model_used"] else "",
            note="最新风险已收紧" if stale else head["degrade_label"],
            market_mainline_summary=run["market_mainline_summary"],
        )
    review = manifest["review"]
    return replace_focus({**review, "play_script": dict(review["play_script"])}, focus)
