"""Read-only fundamentals, chip concentration, 5-day capital flow & deterministic risk checklist service."""

from __future__ import annotations

import json
import math
import re
from datetime import date, timedelta
from typing import Any

from fastapi import HTTPException

from app.config import Settings, get_settings
from app.connectors import meoz_flagship
from app.connectors.meoz_flagship import fetch_stock_risk_and_fundamentals
from app.domains.cross_market.flow_guard import sanitize_main_net_yi
from app.domains.market import fundamentals_schemas as fs
from app.domains.market import sessions
from app.domains.market.directory_service import get_latest_real_trade_date, normalize_symbol
from app.domains.market.pulse_fields import observed
from app.storage.duckdb_client import DuckDBClient

_RAW_SYM_RE = re.compile(r"^(?:(?:SH|SZ|BJ)?[0-9]{6}|[0-9]{6}\.(?:SH|SZ|BJ))$")
_CANON_SYM_RE = re.compile(r"^[0-9]{6}\.(?:SH|SZ|BJ)$")
_DANGER_FC = ("首亏", "续亏", "增亏", "预亏", "亏损")
_WARN_FC = ("略减", "预减", "不确定", "减亏")
_PASS_FC = ("预增", "略增", "续盈", "扭亏", "盈利")
_DANGER_ANN = ("减持", "解禁", "立案", "处罚", "退市", "违规", "冻结", "违约", "诉讼")
_WARN_ANN = ("问询", "关注函", "警示函", "风险提示", "异常波动", "监管函")
_MAX_FLOW_YI = 500.0


def validate_ashare_symbol(raw_symbol: str) -> str:
    clean = str(raw_symbol or "").strip().upper()
    sym = normalize_symbol(clean) if clean and _RAW_SYM_RE.fullmatch(clean) else ""
    if not _CANON_SYM_RE.fullmatch(sym):
        raise HTTPException(status_code=422, detail="股票代码格式无效，请输入标准 A 股代码")
    return sym


def _parse_iso_date(raw: str | None, label: str) -> date | None:
    txt = str(raw or "").strip()
    if not txt:
        return None
    if len(txt) == 8 and txt.isdigit():
        txt = f"{txt[:4]}-{txt[4:6]}-{txt[6:8]}"
    try:
        return date.fromisoformat(txt[:10])
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"{label}无效") from exc


def _fmt_holders(count: int) -> str:
    return f"{count / 10000:.2f}万户" if count >= 10000 else f"{count:,}户"


def _channel_pair(row: dict[str, Any], flags: set[str], flag: str, bal_col: str, net_col: str) -> tuple[float | None, float | None, bool]:
    bal_raw, net_raw = observed(row.get(bal_col)), observed(row.get(net_col))
    if not (flag in flags or (bal_raw is not None and bal_raw > 0) or (net_raw is not None and net_raw != 0)):
        return None, None, False
    bal = round(bal_raw, 4) if (bal_raw is not None and bal_raw >= 0) else None
    raw_net = row.get(net_col)
    if raw_net is None:
        return bal, None, False
    try:
        val = float(raw_net)
    except (TypeError, ValueError, OverflowError):
        return bal, None, True
    return (bal, round(val, 4), False) if (math.isfinite(val) and abs(val) <= _MAX_FLOW_YI) else (bal, None, True)


def _safe_one(db: DuckDBClient, sql: str, params: list[Any]) -> dict[str, Any] | None:
    try:
        return db.fetchone_dict(sql, params)
    except Exception:
        return None


def _query_latest_turnover_yi(db: DuckDBClient, sym: str, cutoff_iso: str) -> float | None:
    for tbl, col in (("screener_daily_snapshot", "amount_yi"), ("daily_quotes", "turnover_yi")):
        val = observed((_safe_one(db, f"SELECT {col} AS amt FROM {tbl} WHERE UPPER(symbol)=? AND trade_date<=? ORDER BY trade_date DESC LIMIT 1", [sym, cutoff_iso]) or {}).get("amt"), positive=True)
        if val is not None:
            return round(val, 4)
    return None


def _query_local_announcements(db: DuckDBClient, sym: str, cutoff: date) -> tuple[list[dict[str, str]], bool]:
    since_iso, code6 = (cutoff - timedelta(days=30)).isoformat(), sym.split(".")[0]
    try:
        rows = db.fetchall_dicts(
            "SELECT CAST(trade_date AS VARCHAR) AS trade_date, title, symbols_json FROM intel_raw_items "
            "WHERE category='ANNOUNCEMENT' AND trade_date BETWEEN ? AND ? ORDER BY trade_date DESC, published_at DESC LIMIT 200",
            [since_iso, cutoff.isoformat()],
        )
    except Exception:
        return [], False
    matched: list[dict[str, str]] = []
    for row in rows:
        title = str(row.get("title") or "").strip()
        try:
            syms = json.loads(str(row.get("symbols_json") or "[]")) if title else []
        except Exception:
            syms = []
        if title and any(str(s).strip().upper() in (sym, code6) for s in syms):
            matched.append({"date": str(row.get("trade_date") or "")[:10], "title": title[:140]})
    return matched, True


def _query_capital_flow_5d(db: DuckDBClient, sym: str, cutoff_iso: str) -> fs.CapitalFlow5dSummary | None:
    rows: list[dict[str, Any]] | None = None
    for sql in (
        "SELECT CAST(f.trade_date AS VARCHAR) AS trade_date, f.main_net_yi, f.super_large_net_yi, f.large_net_yi, "
        "f.main_net_pct, f.northbound_hold_yi, f.northbound_net_yi, f.margin_balance_yi, f.margin_net_buy_yi, "
        "f.source_flags, COALESCE(s.amount_yi, q.turnover_yi) AS snap_amount_yi FROM stock_capital_flow_daily f "
        "LEFT JOIN screener_daily_snapshot s ON UPPER(s.symbol)=UPPER(f.symbol) AND s.trade_date=f.trade_date "
        "LEFT JOIN daily_quotes q ON UPPER(q.symbol)=UPPER(f.symbol) AND q.trade_date=f.trade_date "
        "WHERE UPPER(f.symbol)=? AND f.trade_date<=? ORDER BY f.trade_date DESC LIMIT 5",
        "SELECT CAST(trade_date AS VARCHAR) AS trade_date, main_net_yi, super_large_net_yi, large_net_yi, main_net_pct, "
        "northbound_hold_yi, northbound_net_yi, margin_balance_yi, margin_net_buy_yi, source_flags, NULL AS snap_amount_yi "
        "FROM stock_capital_flow_daily WHERE UPPER(symbol)=? AND trade_date<=? ORDER BY trade_date DESC LIMIT 5",
    ):
        try:
            rows = db.fetchall_dicts(sql, [sym, cutoff_iso])
            break
        except Exception:
            continue
    if not rows:
        return None
    days, sanitized_days = [], 0
    for row in reversed(rows):
        flags = {tok.strip().lower() for tok in str(row.get("source_flags") or "").split(",") if tok.strip()}
        bound = observed(row.get("snap_amount_yi"), positive=True) or _MAX_FLOW_YI
        raw_main = row.get("main_net_yi")
        has_main = "l2" in flags or "kp" in flags or (raw_main is not None and (not flags or raw_main != 0.0))
        sanitized, cleaned = False, {}
        for col in ("main_net_yi", "super_large_net_yi", "large_net_yi"):
            raw_v = row.get(col)
            v = sanitize_main_net_yi(raw_v, bound) if (has_main and raw_v is not None) else None
            sanitized, cleaned[col] = (sanitized or (has_main and raw_v is not None and v is None)), (round(v, 4) if v is not None else None)
        raw_pct = observed(row.get("main_net_pct"))
        clean_pct = round(raw_pct, 3) if (cleaned["main_net_yi"] is not None and raw_pct is not None) else None
        nb_hold, nb_net, nb_dirty = _channel_pair(row, flags, "nb", "northbound_hold_yi", "northbound_net_yi")
        mg_bal, mg_net, mg_dirty = _channel_pair(row, flags, "margin", "margin_balance_yi", "margin_net_buy_yi")
        sanitized = sanitized or nb_dirty or mg_dirty
        sanitized_days += int(sanitized)
        days.append(fs.CapitalFlowDayPoint(
            trade_date=str(row.get("trade_date") or "")[:10], main_net_yi=cleaned["main_net_yi"],
            super_large_net_yi=cleaned["super_large_net_yi"], large_net_yi=cleaned["large_net_yi"],
            main_net_pct=clean_pct, northbound_hold_yi=nb_hold, northbound_net_yi=nb_net,
            margin_balance_yi=mg_bal, margin_net_buy_yi=mg_net, sanitized=sanitized,
        ))
    v_main, v_mg = [d.main_net_yi for d in days if d.main_net_yi is not None], [d.margin_net_buy_yi for d in days if d.margin_net_buy_yi is not None]
    v_nb_n, v_nb_h = [d.northbound_net_yi for d in days if d.northbound_net_yi is not None], [d.northbound_hold_yi for d in days if d.northbound_hold_yi is not None]
    nb_5d = round(sum(v_nb_n), 4) if v_nb_n else (round(v_nb_h[-1] - v_nb_h[0], 4) if len(v_nb_h) >= 2 else None)
    return fs.CapitalFlow5dSummary(
        days=days, main_net_5d_yi=round(sum(v_main), 4) if v_main else None, margin_net_5d_yi=round(sum(v_mg), 4) if v_mg else None,
        northbound_chg_5d=nb_5d, sanitized_days=sanitized_days, trade_date_latest=days[-1].trade_date if days else None,
    )


def _build_chip_holders(fund_row: dict[str, Any] | None, ref_day: date) -> fs.ChipHoldersSummary | None:
    if not fund_row:
        return None
    hn_raw, chg_raw = observed(fund_row.get("holder_num"), positive=True), observed(fund_row.get("holder_num_chg_pct"))
    holder_num, chg_pct = (int(hn_raw) if hn_raw is not None else None), (round(chg_raw, 2) if chg_raw is not None else None)
    period, next_disc, days_left = (str(fund_row.get("report_period") or "").strip() or None), None, None
    try:
        d_obj = date.fromisoformat(str(fund_row.get("next_disclosure_date") or "").strip()[:10])
        if d_obj >= ref_day:
            next_disc, days_left = d_obj.isoformat(), (d_obj - ref_day).days
    except ValueError:
        pass
    if all(v is None for v in (holder_num, chg_pct, next_disc, period)):
        return None
    return fs.ChipHoldersSummary(as_of_date=str(fund_row.get("as_of_date") or "")[:10] or None, holder_num=holder_num, holder_num_chg_pct=chg_pct, next_disclosure_date=next_disc, disclosure_days_left=days_left, report_period=period)


def _item(key: str, label: str, status: fs.RiskItemStatus, value: str, detail: str) -> fs.RiskCheckItem:
    return fs.RiskCheckItem(key=key, label=label, status=status, value_text=value, detail_text=detail)


def _build_backend_risk_items(
    *, is_st: bool, is_suspended: bool, suspend_reason: str, has_st_evidence: bool,
    forecast: fs.FundamentalsForecast | None, announcements: list[fs.FundamentalsAnnouncement],
    fund_ann_tags: list[str], has_ann_evidence: bool, chip: fs.ChipHoldersSummary | None, flow: fs.CapitalFlow5dSummary | None,
) -> list[fs.RiskCheckItem]:
    if is_st or is_suspended:
        st_parts = [p for p in ("风险警示(ST)" if is_st else "", f"停牌({suspend_reason or '盘中停牌'})" if is_suspended else "") if p]
        st_item = _item("st_suspend", "ST / 停牌", "danger", " · ".join(st_parts), "存在退市风险警示或停牌状态，交易受限")
    else:
        st_item = _item("st_suspend", "ST / 停牌", "pass" if has_st_evidence else "unknown", "正常交易" if has_st_evidence else "暂无", "非 ST 警示标的，未见停牌记录" if has_st_evidence else "暂无风险警示与停牌核验记录")
    if forecast and forecast.type:
        ft, pmin, pmax = forecast.type, forecast.p_change_min, forecast.p_change_max
        rng = f" {pmin:+.0f}%~{pmax:+.0f}%" if (pmin is not None and pmax is not None) else (f" {pmin:+.0f}%" if pmin is not None else "")
        f_st: fs.RiskItemStatus = "danger" if (any(k in ft for k in _DANGER_FC) or (pmin is not None and pmin <= -50.0)) else ("warn" if (any(k in ft for k in _WARN_FC) or (pmin is not None and pmin < 0.0)) else ("pass" if (any(k in ft for k in _PASS_FC) or (pmin is not None and pmin >= 0.0)) else "warn"))
        fc_item = _item("earnings_forecast", "业绩预告", f_st, f"{ft}{rng}".strip(), forecast.summary or f"最近业绩预告类型：{ft}")
    else:
        fc_item = _item("earnings_forecast", "业绩预告", "unknown", "暂无", "近期暂无业绩预告披露")
    d_anns = [a for a in announcements if any(k in a.title for k in _DANGER_ANN)]
    w_anns = [a for a in announcements if a not in d_anns and any(k in a.title for k in _WARN_ANN)]
    d_tags = [t for t in fund_ann_tags if any(k in t for k in _DANGER_ANN)]
    w_tags = [t for t in fund_ann_tags if t not in d_tags and any(k in t for k in _WARN_ANN)]
    if d_anns or d_tags:
        ann_item = _item("announcements_30d", "近 30 日排雷公告", "danger", f"{max(len(d_anns), len(d_tags))} 条高危", f"涉及减持/解禁/立案/处罚：{(d_anns[0].title[:40] if d_anns else d_tags[0])}")
    elif w_anns or w_tags:
        ann_item = _item("announcements_30d", "近 30 日排雷公告", "warn", f"{max(len(w_anns), len(w_tags))} 条留意", f"涉及问询/关注提示：{(w_anns[0].title[:40] if w_anns else w_tags[0])}")
    else:
        ann_item = _item("announcements_30d", "近 30 日排雷公告", "pass" if has_ann_evidence else "unknown", "无异常" if has_ann_evidence else "暂无", "近 30 日未见减持、解禁、立案或问询公告" if has_ann_evidence else "暂无近 30 日排雷公告核验数据")
    if chip and chip.holder_num_chg_pct is not None:
        chg, pfx = chip.holder_num_chg_pct, (f"{_fmt_holders(chip.holder_num)} · " if chip.holder_num else "")
        c_st: fs.RiskItemStatus = "pass" if chg < 0 else ("danger" if chg >= 10.0 else "warn")
        chip_item = _item("chip_holders", "股东户数筹码", c_st, f"{pfx}{chg:+.1f}%", "较上期减少，筹码趋于集中" if chg < 0 else ("较上期大幅增加，筹码明显分散" if chg >= 10.0 else "较上期持平或小幅增加，留意筹码松动"))
    else:
        chip_item = _item("chip_holders", "股东户数筹码", "unknown", _fmt_holders(chip.holder_num) if (chip and chip.holder_num) else "暂无", "缺少较上期户数变动幅度" if (chip and chip.holder_num) else "暂无最新股东户数与筹码变动数据")
    if flow and any(v is not None for v in (flow.main_net_5d_yi, flow.margin_net_5d_yi, flow.northbound_chg_5d)):
        m5, mg5, nb5 = flow.main_net_5d_yi, flow.margin_net_5d_yi, flow.northbound_chg_5d
        if m5 is not None:
            neg_div = any(v is not None and v <= -0.3 and abs(v) > max(0.0, m5) for v in (mg5, nb5))
            fl_st: fs.RiskItemStatus = "pass" if (m5 > 0 and not neg_div) else ("danger" if m5 <= -0.5 else "warn")
            val_txt = f"主力 {m5:+.2f}亿"
        else:
            avail = [v for v in (mg5, nb5) if v is not None]
            fl_st = "pass" if all(v > 0 for v in avail) else ("danger" if sum(avail) <= -0.5 else "warn")
            val_txt = f"融资 {mg5:+.2f}亿" if mg5 is not None else f"北向 {(nb5 or 0.0):+.2f}亿"
        parts = [p for p in (f"5日主力 {m5:+.2f}亿" if m5 is not None else "", f"融资 {mg5:+.2f}亿" if mg5 is not None else "", f"北向 {nb5:+.2f}亿" if nb5 is not None else "", f"含{flow.sanitized_days}日异常流已净化" if flow.sanitized_days else "") if p]
        flow_item = _item("capital_flow_5d", "近 5 日主力/融资/北向", fl_st, val_txt, " · ".join(parts))
    else:
        san = flow.sanitized_days if flow else 0
        flow_item = _item("capital_flow_5d", "近 5 日主力/融资/北向", "unknown", f"暂无({san}日已净化)" if san else "暂无", f"近 5 日中 {san} 日异常数值已净化置空，暂无有效资金流" if san else "近 5 日无有效主力/融资/北向净流记录")
    if chip and chip.disclosure_days_left is not None and chip.next_disclosure_date:
        dl = chip.disclosure_days_left
        d_st: fs.RiskItemStatus = "danger" if dl <= 3 else ("warn" if dl <= 10 else "pass")
        disc_item = _item("disclosure_window", "财报披露窗口", d_st, f"剩 {dl} 天", f"预约披露 {chip.next_disclosure_date}，" + ("财报博弈高危窗口" if dl <= 3 else ("临近财报窗口需留意" if dl <= 10 else "距披露窗口较远")))
    else:
        disc_item = _item("disclosure_window", "财报披露窗口", "unknown", "暂无", "暂无有效未来财报预约披露日")
    return [st_item, fc_item, ann_item, chip_item, flow_item, disc_item]


def get_stock_fundamentals_checklist(
    db: DuckDBClient, symbol: str, *, trade_date: str | None = None, as_of: str | None = None, settings: Settings | None = None,
) -> fs.StockFundamentalsResponse:
    cfg, sym = settings or get_settings(), validate_ashare_symbol(symbol)
    as_of_d, td_d = _parse_iso_date(as_of, "截止日期"), _parse_iso_date(trade_date, "交易日期")
    today = sessions.now_cn().date()
    if as_of_d is not None:
        cutoff, td_iso, ref_day = as_of_d, as_of_d.isoformat(), as_of_d
    elif td_d is not None:
        cutoff, td_iso, ref_day = td_d, td_d.isoformat(), today
    else:
        td_iso = get_latest_real_trade_date(cfg, db=db) or today.isoformat()
        cutoff, ref_day = (_parse_iso_date(td_iso, "交易日期") or today), today
    cutoff_iso = cutoff.isoformat()
    risk = dict(fetch_stock_risk_and_fundamentals(sym, td_iso, settings=cfg))
    flow_5m, auction_ticks = meoz_flagship.fetch_intraday_5m_fund_flow(sym, td_iso, settings=cfg), meoz_flagship.fetch_auction_tick_evolution(sym, td_iso, settings=cfg)
    fund_row = _safe_one(
        db,
        "SELECT CAST(as_of_date AS VARCHAR) AS as_of_date, report_period, roe_pct, rev_yoy_pct, net_profit_yoy_pct, "
        "forecast_type, forecast_profit_min_pct, forecast_profit_max_pct, CAST(next_disclosure_date AS VARCHAR) AS next_disclosure_date, "
        "holder_num, holder_num_chg_pct, is_st_official, is_suspended, major_risk_flag, risk_tags_json "
        "FROM stock_fundamental_risk WHERE UPPER(symbol)=? AND as_of_date<=? ORDER BY as_of_date DESC LIMIT 1",
        [sym, cutoff_iso],
    )
    cap_flow, turnover_yi = _query_capital_flow_5d(db, sym, cutoff_iso), _query_latest_turnover_yi(db, sym, cutoff_iso)
    local_anns, has_ann_tbl = _query_local_announcements(db, sym, cutoff)
    chip = _build_chip_holders(fund_row, ref_day)
    is_st, is_susp = bool(risk.get("is_st")) or bool((fund_row or {}).get("is_st_official")), bool(risk.get("is_suspended")) or bool((fund_row or {}).get("is_suspended"))
    susp_reason = str(risk.get("suspend_reason") or ("停牌" if is_susp else ""))
    raw_fc = risk.get("latest_forecast")
    if isinstance(raw_fc, dict) and raw_fc.get("type") and as_of_d is not None:
        fc_day = str(raw_fc.get("ann_date") or "")[:10]
        raw_fc = raw_fc if (fc_day and fc_day <= cutoff_iso) else None
    forecast = fs.FundamentalsForecast(**raw_fc) if isinstance(raw_fc, dict) and raw_fc.get("type") else None
    if forecast is None and fund_row and str(fund_row.get("forecast_type") or "").strip():
        forecast = fs.FundamentalsForecast(ann_date=str(fund_row.get("as_of_date") or "")[:10], type=str(fund_row["forecast_type"]).strip(), p_change_min=observed(fund_row.get("forecast_profit_min_pct")), p_change_max=observed(fund_row.get("forecast_profit_max_pct")))
    merged_anns, seen_anns = [], set()
    for item in [*(risk.get("recent_announcements") or []), *local_anns]:
        if isinstance(item, dict):
            d_txt, title = str(item.get("date") or "")[:10], str(item.get("title") or "").strip()[:140]
            if title and not ((as_of_d is not None and (not d_txt or d_txt > cutoff_iso)) or (d_txt and d_txt > cutoff_iso)) and (d_txt, title) not in seen_anns:
                seen_anns.add((d_txt, title))
                merged_anns.append(fs.FundamentalsAnnouncement(date=d_txt, title=title))
    merged_anns = sorted(merged_anns, key=lambda x: x.date, reverse=True)[:10]
    try:
        parsed_tags = json.loads(str((fund_row or {}).get("risk_tags_json") or "[]"))
        fund_ann_tags = [str(t) for t in parsed_tags if isinstance(t, str) and "公告" in t] if isinstance(parsed_tags, list) else []
    except Exception:
        fund_ann_tags = []
    alerts = [str(a) for a in (risk.get("risk_alerts") or []) if isinstance(a, str) and (as_of_d is None or not a.startswith(("公告排雷：", "业绩预警：")))]
    if is_st and not any("ST" in a for a in alerts):
        alerts.append("风险警示(ST/*ST)标的，注意退市与涨跌幅约束")
    if is_susp and not any("停牌" in a for a in alerts):
        alerts.append(f"停牌提示：{susp_reason or '停牌中'}")
    alerts.extend(f"公告排雷：{a.title[:60]}" for a in merged_anns if any(k in a.title for k in _DANGER_ANN) and f"公告排雷：{a.title[:60]}" not in alerts)
    roe, rev_yoy, np_yoy = observed(risk.get("roe"), (fund_row or {}).get("roe_pct")), observed(risk.get("rev_yoy"), (fund_row or {}).get("rev_yoy_pct")), observed(risk.get("net_profit_yoy"), (fund_row or {}).get("net_profit_yoy_pct"))
    base_src = str(risk.get("source") or "offline")
    source = "fundamental_snapshot" if (fund_row is not None and base_src == "offline") else (f"{base_src}+snapshot" if fund_row is not None else base_src)
    risk_items = _build_backend_risk_items(
        is_st=is_st, is_suspended=is_susp, suspend_reason=susp_reason, has_st_evidence=(base_src != "offline") or (fund_row is not None),
        forecast=forecast, announcements=merged_anns, fund_ann_tags=fund_ann_tags,
        has_ann_evidence=(base_src != "offline") or (fund_row is not None) or (has_ann_tbl and bool(merged_anns)), chip=chip, flow=cap_flow,
    )
    return fs.StockFundamentalsResponse(
        symbol=sym, trade_date=str(risk.get("trade_date") or td_iso), as_of=as_of_d.isoformat() if as_of_d else None,
        is_st=is_st, is_suspended=is_susp, suspend_reason=susp_reason, up_limit_price=observed(risk.get("up_limit_price"), positive=True),
        down_limit_price=observed(risk.get("down_limit_price"), positive=True), pe_ttm=observed(risk.get("pe_ttm")), pb=observed(risk.get("pb")),
        roe=round(roe, 2) if roe is not None else None, rev_yoy=round(rev_yoy, 2) if rev_yoy is not None else None,
        net_profit_yoy=round(np_yoy, 2) if np_yoy is not None else None, latest_forecast=forecast, recent_announcements=merged_anns,
        risk_alerts=alerts[:8], source=source, flow_5m=flow_5m, auction_ticks=auction_ticks, chip_holders=chip,
        capital_flow_5d=cap_flow, risk_items=risk_items, latest_turnover_yi=turnover_yi,
    )
