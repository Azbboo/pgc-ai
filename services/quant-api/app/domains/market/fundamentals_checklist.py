"""Read-only fundamentals, chip concentration, 5-day capital flow & deterministic risk checklist service."""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any

from fastapi import HTTPException

from app.config import Settings, get_settings
from app.connectors import meoz_flagship
from app.connectors.meoz_flagship import fetch_stock_risk_and_fundamentals
from app.domains.market import fundamentals_schemas as fs
from app.domains.market import sessions
from app.domains.market.directory_service import get_latest_real_trade_date
from app.domains.market.fundamentals_queries import (
    query_capital_flow_5d,
    query_latest_turnover,
    query_local_announcements,
    safe_one,
)
from app.domains.market.pulse_fields import observed
from app.storage.duckdb_client import DuckDBClient

_EXCHANGE_PREFIXES: dict[str, tuple[str, ...]] = {
    "SH": ("60", "68", "90"),
    "SZ": ("00", "30"),
    "BJ": ("43", "83", "87", "92"),
}
_SYM_WITH_EXCH_RE = re.compile(r"^(?:(SH|SZ|BJ)([0-9]{6})|([0-9]{6})\.(SH|SZ|BJ))$")
_BARE_CODE_RE = re.compile(r"^[0-9]{6}$")
_MIN_MARKET_DATE, _MAX_MARKET_DATE = date(1990, 1, 1), date(2099, 12, 31)
_DANGER_FC = ("首亏", "续亏", "增亏", "预亏", "亏损")
_WARN_FC = ("略减", "预减", "不确定", "减亏")
_PASS_FC = ("预增", "略增", "续盈", "扭亏", "盈利")
_DANGER_ANN = ("减持", "解禁", "立案", "处罚", "退市", "违规", "冻结", "违约", "诉讼")
_WARN_ANN = ("问询", "关注函", "警示函", "风险提示", "异常波动", "监管函")


def validate_ashare_symbol(raw_symbol: str) -> str:
    clean = str(raw_symbol or "").strip().upper()
    m = _SYM_WITH_EXCH_RE.fullmatch(clean)
    if m:
        exch, code6 = (m.group(1), m.group(2)) if m.group(1) else (m.group(4), m.group(3))
        if code6.startswith(_EXCHANGE_PREFIXES[exch]):
            return f"{code6}.{exch}"
        raise HTTPException(status_code=422, detail="股票代码与交易所后缀不匹配")
    if _BARE_CODE_RE.fullmatch(clean):
        for exch, prefixes in _EXCHANGE_PREFIXES.items():
            if clean.startswith(prefixes):
                return f"{clean}.{exch}"
    raise HTTPException(status_code=422, detail="股票代码格式无效，请输入标准 A 股代码")


def _parse_iso_date(raw: str | None, label: str) -> date | None:
    txt = str(raw or "").strip()
    if not txt:
        return None
    if len(txt) == 8 and txt.isdigit():
        txt = f"{txt[:4]}-{txt[4:6]}-{txt[6:8]}"
    try:
        parsed = date.fromisoformat(txt[:10])
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"{label}无效") from exc
    if parsed < _MIN_MARKET_DATE or parsed > _MAX_MARKET_DATE:
        raise HTTPException(status_code=422, detail=f"{label}超出有效范围")
    return parsed


def _fmt_holders(count: int) -> str:
    return f"{count / 10000:.2f}万户" if count >= 10000 else f"{count:,}户"


def _build_chip_holders(fund_row: dict[str, Any] | None, ref_day: date) -> fs.ChipHoldersSummary | None:
    if not fund_row:
        return None
    hn_raw = observed(fund_row.get("holder_num"), positive=True)
    chg_raw = observed(fund_row.get("holder_num_chg_pct"))
    holder_num = int(hn_raw) if hn_raw is not None else None
    chg_pct = round(chg_raw, 2) if chg_raw is not None else None
    period = str(fund_row.get("report_period") or "").strip() or None
    next_disc, days_left = None, None
    try:
        d_obj = date.fromisoformat(str(fund_row.get("next_disclosure_date") or "").strip()[:10])
        if d_obj >= ref_day:
            next_disc, days_left = d_obj.isoformat(), (d_obj - ref_day).days
    except ValueError:
        pass
    if all(v is None for v in (holder_num, chg_pct, next_disc, period)):
        return None
    return fs.ChipHoldersSummary(
        as_of_date=str(fund_row.get("as_of_date") or "")[:10] or None,
        holder_num=holder_num,
        holder_num_chg_pct=chg_pct,
        next_disclosure_date=next_disc,
        disclosure_days_left=days_left,
        report_period=period,
    )


def _item(key: str, label: str, status: fs.RiskItemStatus, value: str, detail: str) -> fs.RiskCheckItem:
    return fs.RiskCheckItem(key=key, label=label, status=status, value_text=value, detail_text=detail)


def _classify_ann(text: str) -> tuple[int, str]:
    for kw in _DANGER_ANN:
        if kw in text:
            return 2, kw
    for kw in _WARN_ANN:
        if kw in text:
            return 1, kw
    return 0, ""


def _display_ann_title(title: str, sev: int, kw: str) -> str:
    short = title[:140]
    if sev > 0 and kw and kw not in short:
        return f"{title[:130]}…({kw})"
    return short


def _build_backend_risk_items(
    *,
    is_st: bool,
    is_suspended: bool,
    suspend_reason: str,
    st_verified: bool,
    forecast: fs.FundamentalsForecast | None,
    scored_announcements: list[tuple[int, str, str, str]],
    ann_verified: bool,
    chip: fs.ChipHoldersSummary | None,
    flow: fs.CapitalFlow5dSummary | None,
) -> list[fs.RiskCheckItem]:
    if is_st or is_suspended:
        st_parts = [p for p in ("风险警示(ST)" if is_st else "", f"停牌({suspend_reason or '盘中停牌'})" if is_suspended else "") if p]
        st_item = _item("st_suspend", "ST / 停牌", "danger", " · ".join(st_parts), "存在退市风险警示或停牌状态，交易受限")
    else:
        st_item = _item(
            "st_suspend",
            "ST / 停牌",
            "pass" if st_verified else "unknown",
            "正常交易" if st_verified else "暂无",
            "非 ST 警示标的，未见停牌记录" if st_verified else "暂无风险警示与停牌核验记录",
        )

    if forecast and forecast.type:
        ft, pmin, pmax = forecast.type, forecast.p_change_min, forecast.p_change_max
        rng = f" {pmin:+.0f}%~{pmax:+.0f}%" if (pmin is not None and pmax is not None) else (f" {pmin:+.0f}%" if pmin is not None else "")
        f_st: fs.RiskItemStatus = (
            "danger" if (any(k in ft for k in _DANGER_FC) or (pmin is not None and pmin <= -50.0))
            else ("warn" if (any(k in ft for k in _WARN_FC) or (pmin is not None and pmin < 0.0))
            else ("pass" if (any(k in ft for k in _PASS_FC) or (pmin is not None and pmin >= 0.0)) else "warn"))
        )
        fc_item = _item("earnings_forecast", "业绩预告", f_st, f"{ft}{rng}".strip(), forecast.summary or f"最近业绩预告类型：{ft}")
    else:
        fc_item = _item("earnings_forecast", "业绩预告", "unknown", "暂无", "近期暂无业绩预告披露")

    d_anns = [a for a in scored_announcements if a[0] == 2]
    w_anns = [a for a in scored_announcements if a[0] == 1]
    if d_anns:
        ann_item = _item("announcements_30d", "近 30 日排雷公告", "danger", f"{len(d_anns)} 条高危", f"涉及减持/解禁/立案/处罚：{d_anns[0][2][:40]}")
    elif w_anns:
        ann_item = _item("announcements_30d", "近 30 日排雷公告", "warn", f"{len(w_anns)} 条留意", f"涉及问询/关注提示：{w_anns[0][2][:40]}")
    else:
        ann_item = _item(
            "announcements_30d",
            "近 30 日排雷公告",
            "pass" if ann_verified else "unknown",
            "无异常" if ann_verified else "暂无",
            "近 30 日未见减持、解禁、立案或问询公告" if ann_verified else "暂无近 30 日排雷公告核验数据",
        )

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
    db: DuckDBClient,
    symbol: str,
    *,
    trade_date: str | None = None,
    as_of: str | None = None,
    settings: Settings | None = None,
) -> fs.StockFundamentalsResponse:
    cfg, sym = settings or get_settings(), validate_ashare_symbol(symbol)
    as_of_d, td_d = _parse_iso_date(as_of, "截止日期"), _parse_iso_date(trade_date, "交易日期")
    now_cn = sessions.now_cn()
    today_cn = now_cn.date()
    is_historical = as_of_d is not None and as_of_d < today_cn

    if as_of_d is not None:
        cutoff, td_iso, ref_day = as_of_d, as_of_d.isoformat(), as_of_d
    elif td_d is not None:
        cutoff, td_iso, ref_day = td_d, td_d.isoformat(), today_cn
    else:
        try:
            td_iso = get_latest_real_trade_date(cfg, db=db) or today_cn.isoformat()
        except Exception:
            td_iso = today_cn.isoformat()
        cutoff, ref_day = (_parse_iso_date(td_iso, "交易日期") or today_cn), today_cn
    cutoff_iso = cutoff.isoformat()
    cutoff_ts = (
        datetime(cutoff.year, cutoff.month, cutoff.day, 23, 59, 59, 999999, tzinfo=sessions.CN)
        if (as_of_d is not None or td_d is not None)
        else now_cn
    )

    if is_historical:
        risk: dict[str, Any] = {"symbol": sym, "trade_date": cutoff_iso, "source": "offline", "feed_status": {}}
        flow_5m, auction_ticks = [], []
    else:
        try:
            risk = dict(fetch_stock_risk_and_fundamentals(sym, td_iso, settings=cfg))
        except Exception:
            risk = {"symbol": sym, "trade_date": td_iso, "source": "offline", "feed_status": {}}
        try:
            flow_5m = meoz_flagship.fetch_intraday_5m_fund_flow(sym, td_iso, settings=cfg)
        except Exception:
            flow_5m = []
        try:
            auction_ticks = meoz_flagship.fetch_auction_tick_evolution(sym, td_iso, settings=cfg)
        except Exception:
            auction_ticks = []

    fund_row = safe_one(
        db,
        "SELECT CAST(as_of_date AS VARCHAR) AS as_of_date, report_period, roe_pct, rev_yoy_pct, net_profit_yoy_pct, "
        "forecast_type, forecast_profit_min_pct, forecast_profit_max_pct, CAST(next_disclosure_date AS VARCHAR) AS next_disclosure_date, "
        "holder_num, holder_num_chg_pct, is_st_official, is_suspended "
        "FROM stock_fundamental_risk WHERE UPPER(symbol)=? AND as_of_date<=? ORDER BY as_of_date DESC LIMIT 1",
        [sym, cutoff_iso],
    )
    cap_flow = query_capital_flow_5d(db, sym, cutoff_iso)
    turnover_yi, turnover_date = query_latest_turnover(db, sym, cutoff_iso)
    local_anns, local_ann_verified = query_local_announcements(db, sym, cutoff, cutoff_ts)
    chip = _build_chip_holders(fund_row, ref_day)
    is_st = bool(risk.get("is_st")) or bool((fund_row or {}).get("is_st_official"))
    is_susp = bool(risk.get("is_suspended")) or bool((fund_row or {}).get("is_suspended"))
    susp_reason = str(risk.get("suspend_reason") or ("停牌" if is_susp else ""))

    raw_fc = risk.get("latest_forecast")
    if isinstance(raw_fc, dict) and raw_fc.get("type") and as_of_d is not None:
        fc_day = str(raw_fc.get("ann_date") or "")[:10]
        raw_fc = raw_fc if (fc_day and fc_day <= cutoff_iso) else None
    forecast = fs.FundamentalsForecast(**raw_fc) if isinstance(raw_fc, dict) and raw_fc.get("type") else None
    if forecast is None and fund_row and str(fund_row.get("forecast_type") or "").strip():
        forecast = fs.FundamentalsForecast(
            ann_date=str(fund_row.get("as_of_date") or "")[:10],
            type=str(fund_row["forecast_type"]).strip(),
            p_change_min=observed(fund_row.get("forecast_profit_min_pct")),
            p_change_max=observed(fund_row.get("forecast_profit_max_pct")),
        )

    # Score EVERY 30-day announcement on full untruncated title + summary BEFORE deduplicating;
    # on (date, normalized_title) collision keep the highest severity (and richer summary on tie) (P1-2).
    best_by_key: dict[tuple[str, str], tuple[int, int, str, str, str]] = {}
    for item in [*(risk.get("recent_announcements") or []), *local_anns]:
        if not isinstance(item, dict):
            continue
        d_txt = str(item.get("date") or "")[:10]
        full_title = str(item.get("title") or "").strip()
        full_summary = str(item.get("summary") or "").strip()
        if not full_title:
            continue
        if (as_of_d is not None and (not d_txt or d_txt > cutoff_iso)) or (d_txt and d_txt > cutoff_iso):
            continue
        sev, kw = _classify_ann(f"{full_title} {full_summary}")
        norm_title = " ".join(full_title.split())
        dedupe_key = (d_txt, norm_title)
        cand = (sev, len(full_summary), d_txt, full_title, _display_ann_title(full_title, sev, kw))
        prev = best_by_key.get(dedupe_key)
        if prev is None or (cand[0], cand[1]) > (prev[0], prev[1]):
            best_by_key[dedupe_key] = cand

    scored_anns = [(sev, d_txt, full_title, disp) for sev, _, d_txt, full_title, disp in best_by_key.values()]
    scored_anns.sort(key=lambda x: (x[0], x[1]), reverse=True)
    display_anns = [fs.FundamentalsAnnouncement(date=d, title=disp) for _, d, _, disp in scored_anns[:10]]

    alerts = [str(a) for a in (risk.get("risk_alerts") or []) if isinstance(a, str) and (as_of_d is None or not a.startswith(("公告排雷：", "业绩预警：")))]
    if is_st and not any("ST" in a for a in alerts):
        alerts.append("风险警示(ST/*ST)标的，注意退市与涨跌幅约束")
    if is_susp and not any("停牌" in a for a in alerts):
        alerts.append(f"停牌提示：{susp_reason or '停牌中'}")
    alerts.extend(f"公告排雷：{disp[:60]}" for sev, _, _, disp in scored_anns if sev == 2 and f"公告排雷：{disp[:60]}" not in alerts)

    roe = observed(risk.get("roe"), (fund_row or {}).get("roe_pct"))
    rev_yoy = observed(risk.get("rev_yoy"), (fund_row or {}).get("rev_yoy_pct"))
    np_yoy = observed(risk.get("net_profit_yoy"), (fund_row or {}).get("net_profit_yoy_pct"))
    base_src = str(risk.get("source") or "offline")
    source = "fundamental_snapshot" if (fund_row is not None and base_src == "offline") else (f"{base_src}+snapshot" if fund_row is not None else base_src)
    feed_status = risk.get("feed_status") if isinstance(risk.get("feed_status"), dict) else {}
    st_verified = (not is_historical) and bool(feed_status.get("st")) and bool(feed_status.get("suspend"))
    ann_verified = ((not is_historical) and bool(feed_status.get("announcements"))) or local_ann_verified

    risk_items = _build_backend_risk_items(
        is_st=is_st,
        is_suspended=is_susp,
        suspend_reason=susp_reason,
        st_verified=st_verified,
        forecast=forecast,
        scored_announcements=scored_anns,
        ann_verified=ann_verified,
        chip=chip,
        flow=cap_flow,
    )
    return fs.StockFundamentalsResponse(
        symbol=sym,
        trade_date=str(risk.get("trade_date") or td_iso),
        as_of=as_of_d.isoformat() if as_of_d else None,
        is_st=is_st,
        is_suspended=is_susp,
        suspend_reason=susp_reason,
        up_limit_price=observed(risk.get("up_limit_price"), positive=True),
        down_limit_price=observed(risk.get("down_limit_price"), positive=True),
        pe_ttm=observed(risk.get("pe_ttm")),
        pb=observed(risk.get("pb")),
        roe=round(roe, 2) if roe is not None else None,
        rev_yoy=round(rev_yoy, 2) if rev_yoy is not None else None,
        net_profit_yoy=round(np_yoy, 2) if np_yoy is not None else None,
        latest_forecast=forecast,
        recent_announcements=display_anns,
        risk_alerts=alerts[:8],
        source=source,
        flow_5m=flow_5m,
        auction_ticks=auction_ticks,
        chip_holders=chip,
        capital_flow_5d=cap_flow,
        risk_items=risk_items,
        latest_turnover_yi=turnover_yi,
        latest_turnover_date=turnover_date,
    )
