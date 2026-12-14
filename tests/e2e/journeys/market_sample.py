"""Q152 offline browser fixtures only. No live channel, production volume or user data."""

import json
from datetime import date, timedelta
from pathlib import Path

DAY = "2026-12-04"
STOCK = "600410.SH"
LABEL = "星桥样本"
SECTOR = "星桥材料"


def seed(root: Path) -> None:
    from app.config import DEFAULT_SCHEMA_PATH
    from app.domains.market.sessions import session_day
    from app.storage.duckdb_client import DuckDBClient
    from tests._us_test_helpers import seed_test_us_symbol

    db = DuckDBClient(root / "cn.duckdb", DEFAULT_SCHEMA_PATH)
    end = date.fromisoformat(DAY)
    days = [d.isoformat() for delta in range(60, -1, -1) if session_day(d := end - timedelta(days=delta))]
    try:
        db.execute(
            "INSERT OR REPLACE INTO stock_directory(symbol,code,name,cnspell,industry,updated_at) VALUES(?,?,?,?,?,'2026-09-01 02:00')",
            ["600519.SH", "600519", "贵州茅台", "GZMT", "白酒"],
        )
        # Directory names for the public cross-market disclosures, without an invented quote.
        db.executemany(
            "INSERT OR REPLACE INTO stock_directory(symbol,code,name,cnspell,industry,updated_at)"
            " VALUES(?,?,?,?,?,'2026-09-01 02:00')",
            [
                ("601138.SH", "601138", "工业富联", "GYFL", ""),
                ("300308.SZ", "300308", "中际旭创", "ZJXC", ""),
                ("002475.SZ", "002475", "立讯精密", "LXJM", ""),
            ],
        )
        db.executemany(
            """INSERT INTO market_pulse_daily(trade_date,mmdd_label,sh_close,sh_pct,cy_pct,kc50_pct,
            turnover_yi,limit_up_cnt,limit_down_cnt,seal_rate,max_board,sentiment_temp,regime_label,missing_fields_json)
            VALUES (?,?,?,0.1,0.2,0.15,?,?,4,52,4,30,'启动','[]')""",
            [
                (day, day[5:], 3100 + i, 20000 + i * 12, 42 if day == DAY else 35)
                for i, day in enumerate(days)
            ],
        )
        for group, theme, bias in [(0, SECTOR, 1), (1, "夏风装备", -1)]:
            group_id = f"CHECK{group}"
            members = [f"{600410 + group * 200 + i}.SH" for i in range(10)]
            db.execute(
                "INSERT INTO theme_members_cache VALUES (?,?,?)", [days[0], group_id, json.dumps(members)]
            )
            db.execute(
                "INSERT INTO theme_daily_flow(trade_date,theme_code,theme_name) VALUES (?,?,?)",
                [days[0], group_id, theme],
            )
            for i, symbol in enumerate(members):
                name = LABEL if symbol == STOCK else theme[:2] + "甲乙丙丁戊己庚辛壬癸"[i] + "号"
                db.execute(
                    "INSERT INTO stock_directory(symbol,code,name,cnspell,industry,updated_at) VALUES(?,?,?,?,?,'2026-09-01 02:00')",
                    [
                        symbol,
                        symbol[:6],
                        name,
                        "XQYB" if symbol == STOCK else "",
                        "元器件" if not group else "机械",
                    ],
                )
                quotes = []
                flows = []
                px = float(10 + i + group * 4)
                for j, day in enumerate(days):
                    previous = px
                    pct = bias * (0.45 + 0.1 * (j % 4) + (9.55 if day == DAY and i < 2 else 0))
                    px = round(previous * (1 + pct / 100), 2)
                    hi, lo = max(px, previous), min(px, previous)
                    amount = 12 + (10 - i) / 2 + j / 5
                    quotes.append(
                        (
                            day,
                            symbol,
                            name,
                            previous,
                            hi,
                            lo,
                            px,
                            previous,
                            round(100 * (px - previous) / previous, 2),
                            1000000 + j * 20000,
                            amount,
                            1,
                        )
                    )
                    flows.append((day, symbol, bias * 0.2 * amount))
                    if day == DAY and i < 4 and not group:
                        db.execute(
                            """INSERT INTO daily_auction(trade_date,symbol,name,m_price,auc_vol,auc_amt,auc_pct_chg)
                               VALUES (?,?,?,?,2000,?,0)""",
                            [day, symbol, name, previous, previous * 2000],
                        )
                        db.execute(
                            """INSERT INTO auction_candidates_daily(candidate_id,trade_date,symbol,name,is_frozen,updated_at)
                               VALUES (?,?,?,?,TRUE,?)""",
                            [str(i), day, symbol, name, day + " 01:27:00"],
                        )
                db.executemany("INSERT INTO screener_daily_snapshot VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", quotes)
                db.executemany(
                    "INSERT INTO stock_capital_flow_daily(trade_date,symbol,main_net_yi) VALUES (?,?,?)",
                    flows,
                )
        db.execute("""INSERT INTO daily_quotes
            (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,turnover_yi,
             vol_mult_5d,ma5,ma10,ma20,boll_up,boll_low)
            SELECT trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,amount_yi,
                   vol / avg(vol) OVER w5,avg(close) OVER w5,avg(close) OVER w10,avg(close) OVER w20,
                   avg(close) OVER w20 + 2 * stddev_pop(close) OVER w20,
                   avg(close) OVER w20 - 2 * stddev_pop(close) OVER w20
            FROM screener_daily_snapshot
            WINDOW w5 AS (PARTITION BY symbol ORDER BY trade_date ROWS 4 PRECEDING),
                  w10 AS (PARTITION BY symbol ORDER BY trade_date ROWS 9 PRECEDING),
                  w20 AS (PARTITION BY symbol ORDER BY trade_date ROWS 19 PRECEDING)""")
    finally:
        db.close()
    for ticker in ("NVDA", "SPY"):
        seed_test_us_symbol(root / "us.duckdb", root / "parquet", ticker)
