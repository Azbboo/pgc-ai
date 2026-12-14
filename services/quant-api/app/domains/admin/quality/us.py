"""Use the same NY session, quote semantics and expiry parsing as the US workspaces."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from app.domains.market.pulse_fields import observed
from app.domains.us_options.flow_evidence import instant
from app.domains.us_options.observations import chain, day
from app.domains.us_options.rule_evidence import observation_time
from app.domains.us_options.trading_clock import (
    NY_TZ,
    get_us_market_session,
    is_us_market_holiday,
    regular_end,
)
from app.infra.redis_keys import us_chain_key, us_quote_key

from .models import QualityCheck, coverage, level, stamp, stock

PAGES = ["/us/stocks", "/us/options", "/us/flow"]
OPTIONS = ["/us/options", "/us/flow", "/us/lab"]


def _last_close(now: datetime) -> date:
    ny = now.astimezone(NY_TZ)
    d = ny.date()
    if ny.time() < regular_end(d):
        d -= timedelta(days=1)
    while d.weekday() >= 5 or is_us_market_holiday(d):
        d -= timedelta(days=1)
    return d


def stocks(pool: list[str], now: datetime, values: dict) -> QualityCheck:
    session = get_us_market_session(now)
    active = session.session == "REGULAR"
    valid = []
    delayed = []
    samples = []
    other = []
    for symbol in pool:
        raw = values.get(us_quote_key(symbol))
        item = raw if isinstance(raw, dict) else {}
        at = instant(item.get("timestamp_et"))
        if item.get("symbol") != symbol or not observed(item.get("price"), positive=True):
            samples.append(stock(symbol, "无有效报价"))
        elif not observation_time(item, item.get("timestamp_et"), now):
            samples.append(
                stock(
                    symbol,
                    "时间或延迟标记待核对 · " + (at.strftime("%m-%d %H:%M:%S") if at else "无可核验时间"),
                )
            )
        elif at:
            valid.append(at)
            if item.get("is_delayed"):
                delayed.append(symbol)
                other.append(
                    stock(symbol, f"纽约 {at:%H:%M:%S} · 延迟 {int(float(item['delay_minutes']))} 分钟")
                )
    n = len(valid)
    return QualityCheck(
        key="us_quotes",
        market="US",
        label="核心池报价",
        source="纽约交易时段 · 已接收的标的报价",
        day=now.date().isoformat(),
        state=(level(n, len(pool)) if active else "idle") if pool else "unknown",
        matched=n,
        total=len(pool),
        impact=PAGES,
        examples=(samples + other)[:8] if active else [],
        summary=(
            f"{n} 只有可核验报价，其中 {len(delayed)} 只延迟"
            if active
            else f"{session.session_label_cn}，暂停盘中时效检查"
        )
        if pool
        else "没有启用的标的",
        facts={
            "纽约时间": now.strftime("%m-%d %H:%M:%S"),
            "启用标的": str(len(pool)),
            "最近有效报价": max(valid).strftime("%H:%M:%S") if valid else "无可核验时间",
            "延迟": str(len(delayed)) + " 只" if n else "待核验",
            "窗口": "按明确标注的延迟校正，另允许 3 分钟采集间隔",
        },
        next_step="核对纽约交易日、延迟标记和报价时间。日终价格与盘前盘后观察不作为正常交易时段的提醒依据。",
    )


def chains(pool: list[str], now: datetime, runtime: Any, values: dict) -> QualityCheck:
    active = get_us_market_session(now).session == "REGULAR"
    expirations = {}
    expired = 0
    for sym in pool:
        labels = values.get("pgc:us:expirations:" + sym)
        dates = (
            {day(r.get("expiration")) for r in labels if isinstance(r, dict)}
            if isinstance(labels, list)
            else set()
        )
        expirations[sym] = sorted(d for d in dates if d and d >= now.date().isoformat())[:3]
        expired += sum(1 for d in dates if d and d < now.date().isoformat())
    entries = [(s, d) for s in pool for d in expirations[s]]
    delayed = missing = total = invalid = fresh = 0
    seen = set()
    examples = [stock(s, "缺少有效到期日") for s in pool if not expirations[s]]
    for start in range(0, len(entries), 12):
        group = entries[start : start + 12]
        cache = runtime.get_json_many([us_chain_key(s, d) for s, d in group])
        for s, d in group:
            raw = cache.get(us_chain_key(s, d))
            if not isinstance(raw, dict) or not observation_time(raw, raw.get("as_of"), now):
                examples.append(stock(s, d + " · 缺少同日有效链或时间待核对"))
                continue
            sides = (raw.get("calls"), raw.get("puts"))
            if not all(isinstance(rows, list) and all(isinstance(r, dict) for r in rows) for rows in sides):
                invalid += 1
                examples.append(stock(s, d + " · 看涨或看跌合约格式不完整"))
                continue
            contracts = chain(raw, s, d)["contracts"]
            bad = sum(map(len, sides)) - len(contracts)
            incomplete = sum(
                any(
                    r.get(field) is None
                    for field in (
                        "bid",
                        "ask",
                        "mid",
                        "iv",
                        "open_interest",
                        "delta",
                        "gamma",
                        "theta",
                        "vega",
                    )
                )
                for r in contracts
            )
            invalid += bad
            total += len(contracts)
            missing += incomplete
            if not contracts or incomplete or bad:
                examples.append(
                    stock(s, f"{d} · {len(contracts)} 份有效，{incomplete} 份缺项，排除 {bad} 份")
                )
            if contracts:
                fresh += 1
                seen.add(s)
                delayed += int(bool(raw.get("is_delayed")))
    state = level(len(seen), len(pool)) if active else "idle" if pool else "unknown"
    if state == "pass" and (missing or expired or invalid or fresh < len(entries)):
        state = "attention"
    return QualityCheck(
        key="us_chains",
        market="US",
        label="到期日与期权链",
        source="启用标的 · 每只最近三个未过期到期日",
        day=now.date().isoformat(),
        state=state,
        matched=len(seen),
        total=len(pool),
        impact=OPTIONS,
        summary=f"{fresh} 条有效链，{missing} 份合约缺字段" if active else "非正常交易时段，盘中链仅供核对",
        facts={
            "有链标的": coverage(len(seen), len(pool)),
            "有效链": coverage(fresh, len(entries)),
            "延迟链": str(delayed),
            "已过期日期": str(expired),
            "合约总数": f"{total:,}",
            "排除的异常或重复合约": str(invalid),
            "缺项检查": "双边价、中间价、隐含波动率、持仓量与四项敏感度",
        },
        examples=examples[:8] if active else [],
        next_step="核对合约代码、到期日及双边价，缺价时保留空值。手填沙盘价仅用于本人试算。",
    )


def daily(pool: list[str], now: datetime, history: Any) -> QualityCheck:
    target = _last_close(now)
    n = len(pool)
    valid = set()
    chain_stocks = set()
    samples = []
    contracts = missing = delayed = expired = 0
    latest = None
    first = None
    if pool:
        names = ",".join("?" for _ in pool)
        for row in history.fetchall_dicts(
            f"""SELECT symbol,max(trade_date) AS latest FROM us_underlying_daily
             WHERE symbol IN ({names}) AND trade_date<=? AND isfinite(close) AND close>0 GROUP BY symbol""",
            [*pool, target],
        ):
            d = row["latest"]
            latest = max(d, latest or d)
            first = min(d, first or d)
            if d == target:
                valid.add(row["symbol"])
        for row in history.fetchall_dicts(
            f"""SELECT underlying, count(*) AS total,
             count(*) FILTER (WHERE is_delayed) AS delayed,
             count(*) FILTER (WHERE expiration<trade_date) AS expired,
             count(*) FILTER (WHERE NOT coalesce(bid>0 AND ask>=bid AND isfinite(bid) AND isfinite(ask)
                AND mid>0 AND isfinite(mid) AND implied_volatility>0 AND isfinite(implied_volatility)
                AND open_interest>=0 AND isfinite(delta) AND abs(delta)<=1 AND isfinite(gamma) AND isfinite(theta)
                AND isfinite(vega),false)) AS missing
             FROM us_option_chain_eod WHERE underlying IN ({names}) AND trade_date=? GROUP BY underlying""",
            [*pool, target],
        ):
            contracts += row["total"]
            delayed += row["delayed"]
            expired += row["expired"]
            missing += row["missing"]
            if row["total"] > row["expired"]:
                chain_stocks.add(row["underlying"])
            if row["missing"] or row["expired"]:
                samples.append(
                    stock(row["underlying"], f"缺字段 {row['missing']} 份，过期 {row['expired']} 份")
                )
    for s in pool:
        gaps = [
            label for pool_set, label in [(valid, "收盘价"), (chain_stocks, "期权链")] if s not in pool_set
        ]
        if gaps:
            samples.append(stock(s, "缺" + "、".join(gaps)))
    count = len(valid & chain_stocks)
    return QualityCheck(
        key="us_daily",
        market="US",
        label="美股收盘存档",
        source="纽约市场日线 · 日终期权链",
        day=target.isoformat(),
        state="attention" if n and n == count and (missing or expired) else level(count, n),
        summary=f"{count} 只标的同时具备收盘价和当日期权链" if n else "没有启用的标的",
        facts={
            "应有收盘日": str(target),
            "最近日线范围": stamp(first) + " 至 " + stamp(latest) if latest else "无行情",
            "收盘价": coverage(len(valid), n),
            "期权链": coverage(len(chain_stocks), n),
            "延迟合约": coverage(delayed, contracts),
            "过期合约": str(expired),
            "缺项或异常合约": str(missing),
        },
        examples=samples[:8],
        matched=count,
        total=n,
        impact=["/us/stocks", "/us/options", "/us/review"],
        next_step="核对纽约交易日与提前收盘安排。日终记录只参与历史复核，不用于盘中触发。",
    )
