"""Group independent research opportunities. A strategy badge is not evidence of a second inflow."""

from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
from typing import Any

from app.domains.market.sessions import prior_session
from app.domains.sector.membership import membership_timeline, resolve_sector_def
from app.engines.strategy_arena import STRATEGY_BY_ID
from app.engines.strategy_arena.scoring import clock
from app.utils.math_safe import safe_float

Row = dict[str, Any]


def guide() -> Row:
    return {
        "strategy_id": "opportunities",
        "name": "全市场机会",
        "short_name": "全部机会",
        "tagline": "每只股票只列一次，按量价、资金、板块与环境核对入选依据。",
        "best_stages": [],
        "quadrant": {
            "x_label": "研究排序分", "y_label": "当日涨幅（%）",
            "sweet_x": [76, 99], "sweet_y": [-2, 9.5], "sweet_label": "重点核对区域",
        },
        "guide": {
            "category": "opportunities", "category_label": "跨策略研究",
            "core_logic": "各场景最多取前 48 个原始命中，按股票合并。先排除受保护和暂停进入核心的策略，再按跟踪权重和原评分选择一份代表信号。若全受限，原始结果仍可查。",
            "best_stage_note": "只有可用策略的偏好阶段计入环境依据。",
            "entry_discipline": "核对量价、资金、板块和市场环境。缺少资金或板块支持不进入重点。",
            "risk_warnings": ["同源指标只计一次。策略命中数和研究排序分均不能当作上涨概率。"],
            "exit_discipline": "基本面警示及策略保护保留在原始结果。跟踪样本不足时不调低排序。",
            "thresholds": [
                {"label": "重点研究", "value": "至少两组依据，最多 20 只"},
                {"label": "核心跟踪", "value": "至少三组依据，最多 5 只"},
            ],
        },
    }


def _tail_blocked(pick: Row) -> bool:
    return bool((pick.get("factors") or {}).get("tail_hard_block"))


def _observer(meta: Row) -> bool:
    # The arena supplies the role at publication for dated releases.
    return bool(meta.get("is_retired") or meta["is_observation_demoted"])


def opportunities(
    scans: dict[str, list[Row]], strategies: list[Row], stage: str,
) -> list[Row]:
    by_symbol: dict[str, dict[str, Row]] = defaultdict(dict)
    meta = {s["strategy_id"]: s for s in strategies}
    for sid, rows in scans.items():
        if sid not in meta or sid not in STRATEGY_BY_ID:
            continue
        for pick in rows:
            if pick.get("symbol"):
                by_symbol[pick["symbol"]].setdefault(sid, pick)

    items = []
    for hits in by_symbol.values():
        def active(key: str, hits: dict[str, Row] = hits) -> bool:
            return not (meta[key]["stage_blocked"] or _observer(meta[key])
                        or hits[key].get("insufficient_history") or _tail_blocked(hits[key]))

        def weighted(key: str, hits: dict[str, Row] = hits) -> float:
            return safe_float(hits[key]["score"]) * meta[key]["tracking"]["guard"]["weight"]

        ordered = sorted(hits, key=lambda key: (
            not active(key), meta[key]["tracking"]["guard"]["level"] == "pause", -weighted(key), key,
        ))
        allowed = [key for key in ordered if active(key)]
        representative = ordered[0]
        pick = deepcopy(hits[representative])
        badges = []
        for key in ordered:
            m, p = meta[key], hits[key]
            badges.append({
                "strategy_id": key, "short_name": m["short_name"], "name": m["name"],
                "score": p["score"], "signal_tag": p["signal_tag"], "grade": p["grade"],
                "guard": "blocked" if not active(key) else m["tracking"]["guard"]["level"],
            })
        pick["matched_strategies"] = badges
        pick["hit_strategy_count"] = len(badges)
        pick["signal_tag"] = meta[representative]["short_name"]
        pick["source_strategy"] = representative
        pick["selection_blocked"] = not allowed
        if not allowed:
            pick["protection"] = meta[representative].get("protection") or (
                "竞价尾段砸盘，仅供观察" if _tail_blocked(pick) else
                "策略处于观察期" if _observer(meta[representative]) else "历史行情或对照不全"
            )
        pick["preferred_stage"] = any(stage in STRATEGY_BY_ID[key]["best_stages"] for key in allowed)
        pick["selection_guard"] = meta[representative]["tracking"]["guard"]
        pick["core_paused"] = not any(
            meta[key]["tracking"]["guard"]["level"] != "pause" for key in allowed
        )
        # Only the selected signal contributes score. Never multiply a repeated flow by the hit count.
        factors = dict(pick.get("factors") or {})
        for field in ("main_net_yi", "mf_net_yi", "net_yi"):
            for key in allowed:
                value = (hits[key].get("factors") or {}).get(field)
                if value is not None:
                    factors.setdefault(field, value)
                    break
        pick["factors"] = factors
        score = round(weighted(representative), 2)
        pick["quadrant"] = {**pick["quadrant"], "x": score, "y": pick["pct_chg"],
                            "sweet": bool(allowed) and score >= 76 and -2 <= pick["pct_chg"] <= 9.5}
        items.append(pick)
    items.sort(key=lambda p: (p["selection_blocked"], -p["quadrant"]["x"], p["symbol"]))
    for i, item in enumerate(items, 1):
        item["rank_idx"] = i
    return items


def resonance(scans: dict[str, list[Row]], strategies: list[Row], stage: str) -> tuple[list[Row], int, int]:
    """Raw resonance is ordered by distinct hits. Only one eligible signal supplies a research score."""
    eligible = [s for s in strategies if not s["stage_blocked"] and not _observer(s)]
    usable = {
        s["strategy_id"]: [
            pick for pick in scans.get(s["strategy_id"], [])
            if not pick.get("insufficient_history") and not _tail_blocked(pick)
        ]
        for s in eligible
    }
    items = []
    for item in opportunities(usable, eligible, stage):
        badges = item["matched_strategies"]
        if len(badges) < 2:
            continue
        item["core_paused"] = sum(b["guard"] != "pause" for b in badges) < 2
        item["signal_tag"] = f"{len(badges)} 策略共振"
        names = "、".join(b["short_name"] for b in badges[:4]) + ("等" if len(badges) > 4 else "")
        item["reason_brief"] = f"命中 {names} · {item.get('reason_brief') or badges[0]['short_name']}"
        item["factors"].update(
            hit_strategy_count=len(badges), matched_strategies=badges,
            avg_score=round(sum(b["score"] for b in badges) / len(badges), 1),
        )
        items.append(item)
    items.sort(key=lambda p: (-p["hit_strategy_count"], -p["score"], -p["amount_yi"], p["symbol"]))
    for i, item in enumerate(items, 1):
        item["rank_idx"] = i
    return items[:48], len(eligible), len(strategies) - len(eligible)


def verdicts_for(db: Any, rows: list[Row], day: str, settings: Any, *, dated: bool = False,
                 phase: str = "close") -> list[Row]:
    """Keep vetoed candidates auditable. Never promote a missing verdict as clean."""
    from app.engines.unified_selection import evaluate_unified_batch

    groups = defaultdict(list)
    for row in rows:
        factors = row.get("factors") or {}
        source = row.get("source_strategy") or row.get("strategy_id") or ""
        mode = factors.get("score_clock") or clock(source, row.get("entry_mode") or factors.get("entry_mode"))
        decision = "auction" if mode == "AUCTION_OPEN" else "intraday" if mode == "INTRADAY" else phase
        groups[row.get("strategy_track") or "SHORT_TERM", decision].append(row)
    for (track, decision), group in groups.items():
        try:
            verdicts = evaluate_unified_batch(
                db, group, trade_date=day, strategy_track=track, settings=settings, point_in_time=dated,
                decision_phase=decision,
            )
        except Exception:
            verdicts = {}
        for row in group:
            v = verdicts.get(row["symbol"].upper())
            if not v:
                row["risk_unverified"] = True
                continue
            row["unified_grade"] = v.final_grade if v.gate_passed else "AVOID"
            row["strategy_track"] = v.strategy_track
            row["fundamental_warnings"] = list(v.fundamental_warnings)
            if v.layer2.lhb_auth_badge:
                row["lhb_auth_badge"] = v.layer2.lhb_auth_badge
            if v.layer1 and v.layer1.sector_countertrend_exempt:
                row["sector_countertrend_exempt"] = True
    return rows


def _live_members(db: Any, sector_code: str, level: str, day: str, bars: list[Row]) -> Row:
    """Join dated membership to this request's observed prices, without querying closing candles."""
    prior = prior_session(day)
    if not prior:
        raise ValueError("缺少前一交易日")
    definitions = membership_timeline(db, [prior], level, named=False)[prior]
    _, code, sector = resolve_sector_def({level: definitions}, sector_code, level)
    if not sector:
        raise ValueError("缺少板块成分")
    members = sector["members"]
    items = []
    for bar in bars:
        symbol = bar["symbol"]
        if symbol not in members or bar.get("trade_date") != day or safe_float(bar.get("close")) <= 0:
            continue
        items.append(dict(symbol=symbol, name=bar.get("name"), price=bar["close"], pct_chg=bar.get("pct_chg"),
                          amount_yi=bar.get("raw_amount_yi", bar.get("amount_yi"))))
    items.sort(key=lambda r: (-safe_float(r["pct_chg"]), r["symbol"]))
    return dict(trade_date=day, sector_code=code, sector_name=sector["sector_name"], level=level,
                member_count=len(members), members=members, items=items)


def scoped(db: Any, picks: list[Row], sector_code: str, sector_level: str,
           latest_td: str, stage_key: str, temp: int | None, *, phase: str = "close",
           live_bars: list[Row] | None = None) -> tuple[list[Row], Row]:
    try:
        from app.domains.sector.radar_service import get_sector_constituents

        if phase in {"auction", "intraday"}:
            sec_res = _live_members(db, sector_code.strip(), sector_level or "CONCEPT", latest_td,
                                    (live_bars or []) if phase == "intraday" else [])
        else:
            sec_res = get_sector_constituents(
                db, sector_code.strip(), level=sector_level or "CONCEPT", trade_date=latest_td or None, limit=100,
            )
        if sec_res["trade_date"] != latest_td:
            raise ValueError("该日缺板块快照")
        sec_items = sec_res.get("items") or []
        sec_syms = sec_res.get("members") or {str(it["symbol"]).upper() for it in sec_items}
        matched_picks = [p for p in picks if str(p.get("symbol") or "").upper() in sec_syms]
        seen_syms = {str(p.get("symbol") or "").upper() for p in matched_picks}
        supplemented: list[dict[str, Any]] = []
        for idx_s, it in enumerate(sec_items[:40], start=1):
            sym = str(it["symbol"]).upper()
            if sym in seen_syms:
                continue
            px = safe_float(it.get("price"), 0.0)
            pct = safe_float(it.get("pct_chg"), 0.0)
            amt = safe_float(it.get("amount_yi"), 0.0)
            vr = safe_float(it.get("vol_ratio_5d"), 1.0)
            ret5 = safe_float(it.get("ret_5d_pct"), 0.0)
            boards = int(it.get("boards") or 0)
            sc = round(max(45.0, min(92.0, 58.0 + boards * 8.0 + pct * 1.4 + min(8.0, amt * 0.4) + (4.0 if it.get("is_lhb") else 0.0))), 1)
            supplemented.append(
                {
                    "symbol": sym,
                    "code": str(it.get("code") or sym.split(".")[0]),
                    "name": str(it.get("name") or sym),
                    "industry": str(it.get("industry") or sec_res.get("sector_name") or "A股"),
                    "price": px,
                    "pct_chg": pct,
                    "amount_yi": amt,
                    "score": sc,
                    "grade": "S" if sc >= 82 else ("A" if sc >= 68 else "B"),
                    "rank_idx": len(matched_picks) + idx_s,
                    "emotion_stage": stage_key,
                    "emotion_temp": temp,
                    "sector_zt_count": sum(1 for x in sec_items if int(x.get("boards") or 0) > 0),
                    "signal_tag": str(it.get("role_tag") or "板块成员"),
                    "reason_brief": str(it.get("note") or f"{sec_res.get('sector_name')} 板块成分"),
                    "quadrant": {
                        "x": round(vr, 2),
                        "y": round(pct, 2),
                        "size": round(max(6.0, min(26.0, amt * 1.2)), 1),
                        "sweet": bool(pct >= 2.0 and vr >= 1.3),
                    },
                    "factors": {
                        "vol_mult": vr,
                        "ret_5d_pct": ret5,
                        "mf_net_yi": safe_float(it.get("mf_net_yi"), 0.0),
                        "is_sector_member": True,
                        "tier_tags": list(it.get("tier_tags") or []),
                    },
                    "levels": {},
                }
            )
        picks = matched_picks + supplemented
        for r_idx, p in enumerate(picks, start=1):
            p["rank_idx"] = r_idx
        return picks, {
            "sector_code": str(sec_res.get("sector_code") or sector_code),
            "sector_name": str(sec_res.get("sector_name") or sector_code),
            "level": str(sec_res.get("level") or sector_level),
            "member_count": int(sec_res.get("member_count") or len(sec_items)),
            "strategy_matched_count": len(matched_picks),
            "total_returned": len(picks),
        }
    except Exception:
        return [], {"sector_code": sector_code, "level": sector_level, "sector_name": sector_code,
                    "member_count": 0, "strategy_matched_count": 0, "total_returned": 0, "unavailable": True}
