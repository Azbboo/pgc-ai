"""Curated issuer pairs with dated public documents, separate from directional assumptions."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.config import Settings
from app.domains.market.sessions import CN, closed_through
from app.domains.us_options.directory import directory
from app.storage.duckdb_client import DuckDBClient


class Relation(BaseModel):
    model_config = ConfigDict(frozen=True)
    us: str
    cik: str
    cn: str
    name: str
    stage: str
    relation: Literal["cooperation", "secondary", "indirect"]
    day: date
    source: str
    url: str
    fact: str
    limit: str


# Page anchors refer to the disclosure PDFs. Dates lack intraday precision and become usable next day.
LINKS = (
    Relation(
        us="NVDA",
        cik="0001045810",
        cn="601138.SH",
        name="工业富联",
        stage="服务器代工",
        relation="cooperation",
        day=date(2026, 4, 29),
        source="工业富联披露 · 第 71 页",
        url="https://static.cninfo.com.cn/finalpage/2026-04-29/1225231683.PDF#page=71",
        fact="工业富联披露与英伟达开展服务器代工及机器人应用合作。",
        limit="现有披露无法确定本季订单占比、交付时间或毛利变化。",
    ),
    Relation(
        us="NVDA",
        cik="0001045810",
        cn="300308.SZ",
        name="中际旭创",
        stage="数据中心互联 → 光模块",
        relation="indirect",
        day=date(2026, 3, 31),
        source="中际旭创年报 · 第 16 页",
        url="https://static.cninfo.com.cn/finalpage/2026-03-31/1225056459.PDF#page=16",
        fact="中际旭创年报讨论了算力集群扩张对数通光模块需求的影响。",
        limit="从算力投资推测互联需求。没有据此认定客户关系，需另查网络架构和出货。",
    ),
    Relation(
        us="AAPL",
        cik="0000320193",
        cn="002475.SZ",
        name="立讯精密",
        stage="消费电子供应链",
        relation="secondary",
        day=date(2026, 4, 9),
        source="产业链企业披露 · 第 6 页",
        url="https://static.cninfo.com.cn/finalpage/2026-04-09/1225287507.PDF#page=6",
        fact="一家上游企业在风险披露中将立讯精密列入苹果产业链。",
        limit="第三方描述仅作关联线索，需向双方核对产品份额、客户与订单。",
    ),
)


def links(db: DuckDBClient, settings: Settings, at: datetime) -> list[Relation]:
    listings = directory(settings)[0]
    companies = {
        r["symbol"]: r["name"]
        for r in db.fetchall_dicts(
            "SELECT symbol,name FROM stock_directory WHERE symbol IN (" + ",".join("?" for _ in LINKS) + ")",
            [r.cn for r in LINKS],
        )
    }
    return [
        row
        for row in LINKS
        if row.day < at.astimezone(CN).date()
        and companies.get(row.cn) == row.name
        and row.us in listings
        and listings[row.us].cik == row.cik
    ]


class Group(BaseModel):
    level: Literal["CONCEPT", "INDUSTRY", "SUPER"]
    code: str
    label: str
    day: date


def groups(db: DuckDBClient, cn: str, at: datetime) -> list[Group]:
    """Only exact memberships for each level's last complete snapshot, never a name join."""
    if not cn:
        return []
    rows = db.fetchall_dicts(
        """WITH latest AS (
           SELECT level,max(trade_date) AS trade_date FROM sector_member_map
           WHERE trade_date<=? AND level IN ('CONCEPT','INDUSTRY','SUPER') GROUP BY level)
        SELECT level,sector_code,sector_name,trade_date FROM sector_member_map JOIN latest USING (trade_date,level)
        WHERE symbol=? AND sector_name<>'' ORDER BY level DESC,sector_name,sector_code LIMIT 30""",
        [closed_through(at), cn],
    )
    return [
        Group(level=r["level"], code=r["sector_code"], label=r["sector_name"], day=r["trade_date"])
        for r in rows
    ]
