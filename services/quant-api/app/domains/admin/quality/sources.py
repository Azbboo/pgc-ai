"""Coverage and timestamp evidence for auction, minutes, dated membership and archives."""

from __future__ import annotations

from datetime import UTC, date, time, timedelta

from app.domains.market.sessions import CN, closed_through, domestic_day
from app.domains.sector.membership import membership_timeline
from app.domains.strategy.tracking import RULESET as STRATEGY_RULESET
from app.engines.sector_decision import RULESET as SECTOR_RULESET

from .local import Context, session_through
from .models import QualityCheck, QualityExample, coverage, level, stamp


def auction(c: Context) -> QualityCheck:
    clock = c.clock.time()
    trading = domestic_day(c.clock.date() - timedelta(days=1)) == c.clock.date()
    active = trading and time(9, 15) <= clock < time(9, 25)
    phase = "非竞价时段"
    if active:
        phase = "可撤单期" if clock < time(9, 20) else "不可撤单期"
    elif trading and clock >= time(9, 25):
        phase = "竞价已结束"
    day = c.db.fetch_scalar("SELECT max(trade_date) FROM daily_auction")
    target = session_through(c.clock.date() - timedelta(days=int(clock < time(9, 25))))
    valid = {
        r["symbol"]
        for r in c.db.fetchall_dicts(
            "SELECT symbol FROM daily_auction WHERE trade_date=? AND isfinite(m_price) AND m_price>0", [day]
        )
    }
    frames = c.db.fetch_scalar("SELECT count(*) FROM daily_auction_fd_frames WHERE trade_date=?", [day])
    matched = len(c.directory & valid)
    state = level(matched, len(c.directory)) if day and target else "unknown"
    if day and (day > c.clock.date() or (target and day < target)):
        state = "error"
    elif active and day and day == c.clock.date():
        state = "idle"
    return QualityCheck(
        key="auction",
        label="集合竞价",
        source="竞价行情 · 封单时点记录",
        state=state,
        day=day.isoformat() if day else None,
        matched=matched,
        total=len(c.directory),
        impact=["/screener", "/echelon"],
        summary=f"{phase}，最近可核对 {matched:,} 只" if day else f"{phase}，尚无可用竞价记录",
        facts={
            "上海时段": phase,
            "最近应定格日": stamp(target),
            "有效竞价价格": coverage(matched, len(c.directory)),
            "封单时点记录": str(frames),
            "范围": "股票目录，停牌与无竞价标的需另核",
        },
        next_step="对照竞价采集任务。09:25 前只作预览，缺少定格价或封单时点的股票不应据此判断封单变化。",
    )


def minutes(c: Context) -> QualityCheck:
    origin = c.db.fetch_scalar("""SELECT COUNT(*) FROM information_schema.columns
        WHERE table_name='intraday_vwap_bars' AND column_name='import_batch'""")
    row = (
        c.db.fetchone_dict(
            """SELECT count(DISTINCT symbol) AS stocks,count(*) AS points,max(minute_label) AS last_label
            FROM intraday_vwap_bars WHERE trade_date=? AND coalesce(import_batch,'')<>''
              AND price>0 AND isfinite(price) AND vwap_price>0 AND isfinite(vwap_price)
              AND regexp_full_match(minute_label,'[0-2][0-9]:[0-5][0-9](:00)?')
              AND (left(minute_label,5) BETWEEN '09:30' AND '11:30' OR left(minute_label,5) BETWEEN '13:00' AND '15:00')
              AND minute_label <= ?""",
            [c.day, c.clock.strftime("%H:%M") if c.day == c.clock.date() else "15:00"],
        )
        if origin and c.day and c.day <= c.clock.date() and c.day.weekday() < 5
        else {}
    )
    n = row.get("stocks", 0)
    return QualityCheck(
        key="minutes",
        label="分时与均价",
        source="已核实的分钟记录",
        state="pass" if n else "unknown",
        day=c.date_label,
        impact=["/", "/replay"],
        summary=f"{n:,} 只股票有分时观测" if n else "没有带采集批次的有效分时记录",
        facts={
            "股票数": str(n),
            "可见分钟记录": f"{row.get('points', 0):,}",
            "末笔时间": stamp(row.get("last_label")),
            "口径": "仅统计有来源、在交易时段内的价格和均价，不代表全市场覆盖",
        },
        next_step="核对分钟文件的交易日、标的和导入批次。分时缺失时切换到已观测的日线。",
    )


def members(c: Context) -> QualityCheck:
    facts = {}
    detail = []
    count = 0
    full = 0
    dated = set()
    for label, code in (("概念", "CONCEPT"), ("行业", "INDUSTRY"), ("大类", "SUPER")):
        groups = membership_timeline(c.db, [c.date_label], code)[c.date_label] if c.day else {}
        matched = total = 0
        for item in groups.values():
            stock_set = item["members"]
            valid = len(stock_set & c.observed)
            matched += valid
            total += len(stock_set)
            full += int(valid == len(stock_set))
            dated.add(item["member_date"])
            if valid < len(stock_set):
                detail.append(
                    (
                        len(stock_set) - valid,
                        QualityExample(
                            label=f"{label} · {item['sector_name']}",
                            note=f"{item['member_date']} 成分有价 {coverage(valid, len(stock_set))}",
                        ),
                    )
                )
        count += len(groups)
        facts[label] = (
            f"{len(groups)} 组 · 成分有价 {coverage(matched, total)}" if groups else "缺少带日期的成分"
        )
    if dated:
        facts["成分来源日期"] = f"{min(dated)} 至 {max(dated)}" if len(dated) > 1 else max(dated)
    facts["范围"] = "按可见分类和成分版本核对，同股跨组分别计数。排除当前目录推断的历史成分。"
    state = level(full, count)
    if state == "pass" and "缺少带日期的成分" in facts.values():
        state = "attention"
    return QualityCheck(
        key="members",
        label="主线与成分",
        source="带日期成分表 · 全市场日行情",
        day=c.date_label,
        state=state,
        summary=f"{full} / {count} 组全部有价" if count else "缺少可追溯的成分版本",
        facts=facts,
        matched=full,
        total=count,
        impact=["/theme", "/atlas", "/replay"],
        examples=[item for _, item in sorted(detail, key=lambda p: -p[0])[:7]],
        next_step="检查成分版本日及股票有效价格。页面加载行数、筛选命中数和成分总数应分别核对。",
    )


def _sessions(until: date) -> list[date]:
    days = []
    for offset in range(60):
        d = until - timedelta(days=offset)
        if domestic_day(d - timedelta(days=1)) == d:
            days.append(d)
        if len(days) == 20:
            break
    return days


def archives(c: Context) -> QualityCheck:
    days = _sessions(closed_through(c.clock))
    dates = (
        {
            r["trade_date"]
            for r in c.db.fetchall_dicts(
                """SELECT DISTINCT trade_date FROM screener_daily_snapshot
        WHERE trade_date>=? AND close>0 AND isfinite(close)""",
                [days[-1]],
            )
        }
        if days
        else set()
    )
    summary = {}
    evidence = {}
    for title, table, ruleset in [
        ("主线", "sector_close_archive", SECTOR_RULESET),
        ("策略", "strategy_close_archive", STRATEGY_RULESET),
    ]:
        known = set()
        namespace = "AND level NOT LIKE 'LP:%'" if table == "sector_close_archive" else ""
        rows = (
            c.db.fetchall_dicts(
                f"""SELECT trade_date,ruleset,published_at FROM {table} WHERE trade_date>=?
            AND trade_date<=? {namespace} AND coalesce(CAST(payload AS VARCHAR),'') NOT IN ('','{{}}')""",
                [days[-1], days[0]],
            )
            if days and table in c.tables
            else []
        )
        for row in rows:
            published = row["published_at"].replace(tzinfo=UTC).astimezone(CN)
            if (
                row["ruleset"] == ruleset
                and published.date() == row["trade_date"]
                and published.time() >= time(15, 5)
                and published <= c.clock
            ):
                known.add(row["trade_date"])
        evidence[title] = known
        summary[title + "归档"] = f"{coverage(len(known & set(days)), len(days))} · {ruleset}"
    summary["已有行情"] = coverage(len(dates & set(days)), len(days))
    summary["范围"] = "最近 20 个已收盘交易日，仅计当天收盘后留存且版本可核对的记录"
    samples = []
    for day in days:
        missing = [key for key, pool in {"行情": dates, **evidence}.items() if day not in pool]
        if missing:
            samples.append(QualityExample(label=str(day), note="待核实" + "、".join(missing)))
    n = len(days) - len(samples)
    return QualityCheck(
        key="archives",
        label="回放与策略留档",
        state=level(n, len(days)),
        day=days[0].isoformat() if days else None,
        matched=n,
        total=len(days),
        impact=["/replay", "/screener", "/theme"],
        source="收盘快照 · 主线档案 · 策略版本",
        summary=f"{len(samples)} 个交易日存在缺口" if days else "交易日历待核对",
        facts=summary,
        examples=samples[:8],
        next_step="核对收盘采集与版本发布时间。缺少当时留档的日期只可回看原始事实，不得用后续版本回填。",
    )


def sync(c: Context) -> QualityCheck:
    rows = c.db.fetchall_dicts("""SELECT status,target_trade_date,finished_at FROM sync_job_runs
        ORDER BY started_at DESC LIMIT 20""")
    last = c.db.fetch_scalar("SELECT MAX(finished_at) FROM sync_job_runs WHERE status='success'")
    count = sum(r["status"] == "success" for r in rows)
    fail = sum(r["status"] == "failed" for r in rows)
    names = {"success": "成功", "partial": "部分完成", "failed": "失败"}
    state = "unknown"
    if rows:
        state = (
            "pass"
            if rows[0]["status"] == "success"
            else "error"
            if rows[0]["status"] == "failed"
            else "attention"
        )

    def when(value):
        return stamp(value.replace(tzinfo=UTC).astimezone(CN) if value else None)

    return QualityCheck(
        key="sync",
        market="platform",
        label="同步与恢复",
        state=state,
        source="行情任务执行记录",
        impact=["/admin/data", "/", "/screener"],
        summary="最近一次同步" + names.get(rows[0]["status"], "待核对") if rows else "还没有同步记录",
        facts={
            "最近成功": when(last),
            "近 20 次实有": str(len(rows)),
            "成功": str(count),
            "失败": str(fail),
            "其他": str(len(rows) - count - fail),
        },
        examples=[
            QualityExample(
                label=stamp(r["target_trade_date"]),
                note=f"{names.get(r['status'], '待核对')} · {when(r['finished_at'])}",
            )
            for r in rows[:5]
        ],
        next_step="在数据管理核对目标交易日。待新批次完成后重新检查覆盖与差异，任务成功本身不能证明数据完整。",
    )
