"""Derive eligibility from untrimmed market and seat facts before rendering."""

from app.utils.market_symbols import normalize_symbol

from .clean_mainlines import assign_roles
from .focus_ai_ranker import allocate, candidates
from .focus_qualification import add_windows, first_board, qualify, quota_policy, trend_signals
from .ladder_and_noodles import closing_limit
from .lhb_loader import eligible

ACTIONS = {
    "A": ("明早 09:25 核对竞价承接，高开超过 5% 不追", "跌破今日低点或五日线则放弃"),
    "B": ("回踩五日线时看缩量企稳，等买盘回补", "放量跌破支撑且无法收回则放弃"),
    "C": ("仅作次日 09:25 竞价 +1%~+4.5% 温和放量弱转强观察，绝不追大高开", "竞价转弱低开或尾段砸盘即刻放弃"),
}
STANCE = {
    "ice": "冰点期降低接力仓位，先看跌停家数能否收窄。",
    "ebb": "退潮期降低接力仓位，优先核对风险，少做高位接力。",
    "diverge": "分歧期控制仓位，等核心股回踩确认承接。",
    "climax": "高潮期防一致转分歧，不追高位加速。",
    "start": "启动期轻仓观察，等量能与领涨方向确认。",
    "ferment": "发酵期聚焦主线，结合板块扩散决定仓位。",
}


BADGES = {
    "A1": "多日加仓",
    "A2": "机构游资共振",
    "A3": "前排合力",
    "B1": "主线中军",
    "B2": "细分潜伏",
    "B3": "趋势低吸",
    "C": "主线分歧",
}
SOFT = {"高标断板核", "断板大阴警示"}


def render_focus(base, rows, *, public=False):
    result = {**base, "tier_a": [], "tier_b": [], "tier_c": []}
    rejected = []
    for row in sorted(rows, key=lambda r: (r["final_tier"], r["final_rank"] or 0, r["symbol"])):
        tier = row["final_tier"]
        sym = row["symbol"]
        if tier == "REJECTED" and public:
            rejected.append(
                dict(
                    symbol=sym,
                    code=sym[:6],
                    name=row["name"],
                    ai_reason=row.get("verdict_reason", ""),
                    mainline_tag=row.get("mainline_tag", ""),
                    ai_verdict="REJECT",
                )
            )
        if tier not in ACTIONS:
            continue
        f = row["quant_facts"]
        lane = next(code for code in row["source_codes"] if code.startswith(tier))
        anchor, risk = ACTIONS[tier]
        info = {k: f.get(k) for k in ("name", "industry", "close", "pct_chg", "amount_yi")}
        evidence = BADGES[lane]
        if lane == "A1":
            evidence += f"，近三个榜日机构与北向净买 {sum(f['institutional_days']):.1f} 万元。"
        elif lane in ("A2", "A3"):
            evidence += f"，机构与高可信游资净买 {f['raw_total_wan']:.1f} 万元。"
        elif lane == "B1":
            evidence += f"，近五日 {f['ret_5d']:+.2f}%，主力净流入 {f['main_net_yi']:.2f} 亿。"
        elif lane == "B2":
            evidence += "，回踩二十日线附近留意企稳。"
        elif lane == "B3":
            evidence += "，高评级趋势信号，留意缩量回踩。"
        else:
            evidence += "，盘中曾开板，次日竞价待核。"
        tag = row.get("mainline_tag") or ""
        info.update(
            symbol=sym,
            code=sym[:6],
            tier=tier,
            badges=[BADGES[lane]],
            mainline_tag=tag,
            evidence=(tag + " · " if tag else "") + evidence,
            watch_anchor=anchor,
            risk_line=risk,
        )
        if public and row.get("ai_verdict"):
            info.update(
                ai_verdict=row["ai_verdict"],
                mainline_role=row["mainline_role"],
                catalyst_grade=row["catalyst_grade"],
                ai_reason=row["verdict_reason"],
                invalidation=row["invalidation"],
            )
        result["tier_" + tier.lower()].append(info)
    if public:
        result["rejected_items"] = rejected
    policy = result["quota_policy"]
    result["summary"] = {
        **{k + "_count": len(result[k]) for k in ("tier_a", "tier_b", "tier_c")},
        "avoid_count": len(result["avoid_zone"]),
        "emotion_stance": STANCE.get(policy["stage_key"], "情绪记录不足，暂以观察为主。"),
        "quota_note": policy["note"],
    }
    return result


def risk_lists(camps, warnings, watch):
    hard, soft = {}, {}

    def exclude(row, label):
        sym = normalize_symbol(row["symbol"])
        dst = soft if label in SOFT else hard
        dst.setdefault(
            sym, (label, row.get("trap_reason") or row.get("evidence") or row.get("shape_tag"), row)
        )

    for row in camps["capital_traps"]:
        exclude(row, row["trap_label"])
    for row in warnings["limit_downs_and_nukes"]:
        exclude(row, row["risk_tag"])
    for row in warnings["broken_boards"]:
        if row["risk_tag"] == "炸板大面":
            exclude(row, row["risk_tag"])
    for row in warnings["deep_retrace_traps"]:
        exclude(row, "冲高回落大面")
    for row in watch:
        if row.get("risk_flag"):
            exclude(row, row["risk_flag"])
    return hard, {s: info for s, info in soft.items() if s not in hard}


def build_focus_watchlist(
    db,
    target_td,
    *,
    capital_camps,
    flows,
    stage_key,
    mainlines,
    space_dragons,
    snap_by_sym,
    dir_map,
    versions,
    broken_board_watch,
    noodle_warnings,
    sealed,
    state=None,
    capture=None,
):
    if state is None:
        from .focus_qualification import index_regime, observed_market

        state = dict(
            market=observed_market(db, target_td),
            index=index_regime(db, target_td),
            lines=[],
            broken={},
            limit_complete=bool(sealed),
        )
    market = state["market"]
    policy = quota_policy(stage_key, state["index"], any(f["tradable"] for f in market.values()))
    hard, soft = risk_lists(capital_camps, noodle_warnings, broken_board_watch)
    latent = {
        pick["symbol"]: {**pick, "source": direction["source"], "code": direction["code"]}
        for direction in (capture or {}).get("latent", [])
        for pick in direction["picks"]
    }
    trend = trend_signals(db, target_td, versions)
    locked = {r["symbol"] for r in space_dragons if r.get("seal_quality") == "一字加速"}
    source = set(flows) | set(latent) | set(trend) | {s for s, f in market.items() if f.get("mainline_tag")}
    source.update(
        s
        for (s,) in db.fetchall_tuples(
            "SELECT DISTINCT symbol FROM strategy_daily_picks WHERE trade_date=?", [target_td]
        )
    )
    source.update(r["symbol"] for r in space_dragons + broken_board_watch)
    veto = (capture or {}).get("hard_veto", {})
    source.update(veto)
    for s in veto:
        reasons = veto.get(s) if isinstance(veto, dict) else []
        hard.setdefault(s, ("精选硬否决", "，".join(reasons or ["触发个股风险红线"]), market.get(s, {})))
    for s, f in market.items():
        if not f["tradable"] or not eligible(s, f["name"]):
            hard.setdefault(s, ("交易受限", "当日不符合交易或风险条件。", f))
        elif s not in hard:
            locked_close = closing_limit(s, f)
            if locked_close is None:
                hard[s] = ("收盘行情异常", "昨收、最低或收盘价无法核实，暂停筛选。", f)
            elif locked_close:
                hard[s] = ("跌停核按钮", "当日收盘封死跌停。", f)
    facts = {s: dict(market[s]) for s in sorted(source) if s in market}
    add_windows(db, target_td, facts)
    for s, f in facts.items():
        if f.get("danger"):
            hard[s] = ("严重异动预警", f["danger"], f)
        flow = flows.get(s, {})
        top = flow.get("stock", {})
        board = sealed.get(s)
        first = first_board(f, board, state["limit_complete"])
        f.update(
            static_industry=(dir_map.get(s) or {}).get("industry") or f.get("static_industry"),
            industry=(snap_by_sym.get(s) or {}).get("industry") or f.get("industry") or "—",
            locked=s in locked,
            is_sealed_1b=first,
            opened=s in state["broken"] or ((board or {}).get("open_times") or 0) > 0,
            hard=s in hard,
            soft=s in soft and s not in hard,
            latent=latent.get(s),
            trend=trend.get(s),
            seats_verified=flow.get("seats_verified", False),
            lasa_seat_count=top.get("lasa_seat_count"),
            resonance=flow.get("resonance"),
            institutional_days=flow.get("institutional_days", []),
        )
        if flow:
            net = flow["net"]
            f.update(
                raw_total_wan=net["INST"] + net["HOT_HIGH"], inst_wan=net["INST"], hot_wan=net["HOT_HIGH"]
            )
    assign_roles(state, facts, sealed, stage_key)
    for f in facts.values():
        f["lanes"] = qualify(f, policy)
    avoid = []
    for sym, (label, reason, row) in hard.items():
        if label == "交易受限":
            continue
        q = market.get(sym, {})
        avoid.append(
            dict(
                symbol=sym,
                code=sym[:6],
                name=q.get("name") or row.get("name") or sym[:6],
                industry=dir_map.get(sym, {}).get("industry") or "—",
                pct_chg=q.get("pct_chg"),
                close=q.get("close"),
                tags=[label],
                reason=reason,
                risk_line="明日禁止接力，等待风险解除。",
            )
        )
    base = dict(
        avoid_zone=avoid[:6],
        risk_version=2,
        blocked_symbols=sorted(hard.keys() | soft.keys()),
        hard_blocked_symbols=sorted(hard),
        soft_warning_symbols=sorted(soft.keys() - hard.keys()),
        quota_policy=policy,
    )
    pool = candidates(facts, policy)
    if capture is not None:
        capture.update(
            base=base,
            pool=pool,
            qualification={s: f["lanes"] for s, f in facts.items()},
            inputs=state["inputs"],
            pulses=state["pulses"],
            members=state["original_members"],
        )
    return render_focus(base, allocate(pool, policy))
