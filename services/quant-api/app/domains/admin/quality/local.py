"""Last observed date vs expected market session, code coverage and like-for-like checks."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from app.domains.market.freshness import MAX_SYNC_AGE_SECONDS, eligible_batch, in_session
from app.domains.market.sessions import closed_through, domestic_day
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float

from .models import QualityCheck, State, coverage, level, stamp, stock

QUOTE_IMPACT = ["/", "/screener", "/research"]


def session_through(day: date) -> date | None:
    for i in range(14):
        candidate = day - timedelta(days=i)
        if domestic_day(candidate - timedelta(days=1)) == candidate:
            return candidate
    return None


@dataclass
class Context:
    db: DuckDBClient
    clock: datetime
    target: date | None
    day: date | None
    directory: set[str]
    observed: set[str]
    invalid: set[str]
    tables: set[str]

    @property
    def date_label(self) -> str | None:
        return self.day.isoformat() if self.day else None

    @staticmethod
    def read(db: DuckDBClient, clock: datetime) -> Context:
        floor = clock.date() if clock.hour * 60 + clock.minute >= 570 else clock.date() - timedelta(days=1)
        target = session_through(floor)
        day = db.fetch_scalar("SELECT max(trade_date) FROM screener_daily_snapshot")
        # Match the exact B-share exclusion used by full-market stock search.
        directory = {
            r["symbol"]
            for r in db.fetchall_dicts(
                """SELECT symbol FROM stock_directory WHERE code NOT LIKE '90%' AND code NOT LIKE '20%'"""
            )
        }
        quotes = db.fetchall_dicts(
            "SELECT symbol, close FROM screener_daily_snapshot WHERE trade_date=?", [day]
        )
        observed = {r["symbol"] for r in quotes if safe_float(r["close"]) > 0}
        invalid = {r["symbol"] for r in quotes} - observed
        tables = {
            r["table_name"]
            for r in db.fetchall_dicts(
                "SELECT table_name FROM information_schema.tables WHERE table_schema='main'"
            )
        }
        return Context(db, clock, target, day, directory, observed, invalid, tables)


def directory_check(c: Context) -> QualityCheck:
    missing = c.directory - c.observed
    orphan = c.observed - c.directory
    matched, total = len(c.directory & c.observed), len(c.directory)
    state = level(matched, total)
    corrected = 0
    if "market_symbol_corrections" in c.tables:
        corrected = c.db.fetch_scalar(
            """SELECT count(*) FROM market_symbol_corrections
           WHERE trade_date=? AND relation_name='screener_daily_snapshot'""",
            [c.day],
        )
    if c.invalid:
        state = "error"
    elif state == "pass" and orphan:
        state = "attention"
    if not c.day or not total:
        state = "unknown"
    return QualityCheck(
        key="directory",
        label="全市场覆盖",
        state=state,
        day=c.date_label,
        matched=matched,
        total=total,
        impact=QUOTE_IMPACT,
        source="股票目录 · 全市场日行情",
        summary=f"{len(missing):,} 只缺有效价格，{len(orphan):,} 只未匹配目录"
        if c.day and total
        else "目录或快照未就绪",
        next_step="先核对目录更新和交易所代码，再检查上市日期、停牌公告或补采结果。缺价不能直接认定为停牌。",
        facts={
            "有效价格": coverage(matched, total),
            "口径": "与搜索一致，剔除沪深 B 股",
            "非正价或非数值": str(len(c.invalid)),
            "当日代码纠正": str(corrected),
        },
        examples=[stock(s, "价格无效") for s in sorted(c.invalid)[:3]]
        + [stock(s, "缺当日行情") for s in sorted(missing - c.invalid)[:6]]
        + [stock(s, "缺目录匹配") for s in sorted(orphan)[:4]],
    )


def timing(c: Context, runtime: Any) -> QualityCheck:
    market = in_session(c.clock)
    meta = runtime.get_json(f"pgc:screener:last_sync:{c.date_label}") if market and c.day else {}
    symbols, reason = eligible_batch(c.date_label or "", c.clock, meta)
    verified = symbols & c.observed & c.directory
    state: State = "unknown"
    summary = "没有行情日期或交易日历待核验"
    facts = {
        "应有交易日": stamp(c.target),
        "最新行情": stamp(c.day),
        "上海时间": c.clock.strftime("%m-%d %H:%M:%S"),
    }
    if c.day and c.target:
        if c.day > c.clock.date() or session_through(c.day) != c.day:
            state, summary = "error", "行情日期越界或不在已核实交易日历中"
        elif c.day < c.target:
            state, summary = "error", f"行情落后 {(c.target - c.day).days} 个自然日"
        elif market:
            state = level(len(verified), len(c.directory))
            summary = (
                f"{len(verified):,} 只符合提醒时效要求" if not reason else "盘中缺少有效批次，暂停价格提醒"
            )
        else:
            state, summary = "pass", "交易日已对齐，当前处于非连续交易时段"
    if market:
        ts = safe_float(meta.get("ts")) if isinstance(meta, dict) else 0
        age = c.clock.timestamp() - ts
        facts.update(
            {
                "提醒依据": coverage(len(verified), len(c.directory)),
                "距发起采集": f"{int(age)} 秒" if ts and age >= 0 else "时间待核",
                "有效窗口": f"{MAX_SYNC_AGE_SECONDS} 秒内，且同一交易日盘中",
            }
        )
    else:
        facts["价格提醒"] = "非连续交易时段，暂停评估"
    return QualityCheck(
        key="timing",
        label="行情时效",
        day=c.date_label,
        source="全市场日行情 · 最近一批采集凭据",
        state=state,
        summary=summary,
        facts=facts,
        impact=["/", "/trade", "/screener"],
        next_step="核对交易日及采集任务。只有当日盘中新接收且价格有效的标的可以触发提醒。",
    )


def receipts(c: Context) -> QualityCheck:
    row = (
        c.db.fetchone_dict(
            "SELECT * FROM market_feed_receipts ORDER BY trade_date DESC, requested_at DESC LIMIT 1"
        )
        if "market_feed_receipts" in c.tables
        else None
    )
    state: State = "unknown"
    examples = []
    facts = {"当前行情日": stamp(c.day)}
    summary = "历史行情缺少逐批采集记录"
    if row:
        accepted, submitted = row["accepted"], row["submitted"]
        state = (
            "error"
            if not accepted or row["conflicts"]
            else "attention"
            if row["missing_fields"] or row["rejected"] or row["trade_date"] != c.day
            else "pass"
        )
        summary = f"接收 {accepted:,} 条，排除 {row['rejected']:,} 条，冲突 {row['conflicts']:,} 只"
        facts.update(
            {
                "收到记录": str(submitted),
                "请求时间": stamp(row["requested_at"].astimezone(c.clock.tzinfo)),
                "收到时间": stamp(row["received_at"].astimezone(c.clock.tzinfo)),
                "采集阶段": "盘后批次" if row["is_close"] else "盘中批次",
                "量价字段待核": str(row["missing_fields"]),
            }
        )
        try:
            samples = json.loads(row["examples"])
            if isinstance(samples, list):
                examples = [stock(s, "价格冲突，已排除") for s in samples[:6]]
        except (ValueError, TypeError):
            state = "attention"
    return QualityCheck(
        key="receipts",
        label="采集批次",
        day=stamp(row["trade_date"]) if row else None,
        source="日行情回执",
        state=state,
        summary=summary,
        facts=facts,
        examples=examples,
        impact=QUOTE_IMPACT,
        next_step="核对日期、最高最低价与同代码的重复报价。重新采集后复查，失败批次会保留原有记录。",
    )


def consistency(c: Context) -> QualityCheck:
    # Past days only. The current day's cached bar may predate the current batch even after close.
    through = min(c.clock.date() - timedelta(days=1), closed_through(c.clock))
    rows = c.db.fetchall_dicts(
        """WITH days AS (
             SELECT DISTINCT trade_date FROM screener_daily_snapshot WHERE trade_date<=?
             ORDER BY trade_date DESC LIMIT 20
           ), candidates AS (
             SELECT trade_date,symbol,close,'日线缓存' AS origin FROM kline_cache WHERE period='day'
             UNION ALL SELECT trade_date,symbol,close,'个股日行情' FROM daily_quotes
           ), pairs AS (
             SELECT s.trade_date,s.symbol,s.close AS price,t.close AS other,t.origin,
                    ABS(s.close - t.close) >= 0.005 AS differs
             FROM screener_daily_snapshot s JOIN days d USING(trade_date)
             JOIN candidates t USING(trade_date,symbol)
             WHERE isfinite(s.close) AND isfinite(t.close) AND s.close > 0 AND t.close > 0
           ), totals AS (
             SELECT COUNT(*) AS n, COUNT(DISTINCT symbol) AS symbols,
                    COUNT(*) FILTER (WHERE differs) AS discrepancies, MAX(trade_date) AS last_day
             FROM pairs
           ), samples AS (
             SELECT * FROM pairs WHERE differs ORDER BY trade_date DESC,symbol,origin LIMIT 8
           )
           SELECT * FROM totals LEFT JOIN samples ON TRUE
           ORDER BY trade_date DESC,symbol,origin""",
        [through],
    )
    stats = rows[0]
    n = stats["n"]
    differences = stats["discrepancies"]
    summary = f"发现 {differences:,} 组价格差异" if n else "没有可交叉核验的已收盘记录"
    return QualityCheck(
        key="consistency",
        label="跨页收盘价",
        source="搜索与选股日行情 · 图表日线缓存 · 个股日行情",
        state="attention" if differences else "pass" if n else "unknown",
        impact=QUOTE_IMPACT,
        day=stamp(stats["last_day"]) if n else None,
        summary=summary,
        facts={
            "范围": "近 20 个已有快照的交易日，不含今天",
            "口径": "同股、同日、人民币元、不复权",
            "比较组数": f"{n:,}",
            "覆盖股票": f"{stats['symbols']:,}",
        },
        matched=n - differences,
        total=n,
        examples=[
            stock(
                r["symbol"],
                f"{r['trade_date']} · 快照 {r['price']:.2f} 元，{r['origin']} {r['other']:.2f} 元",
            )
            for r in rows
            if r["symbol"]
        ],
        next_step="按历史日核对收盘、更正记录与采集时点。离线日线重叠时优先采用选股快照，请勿用前复权价直接比对。",
    )
