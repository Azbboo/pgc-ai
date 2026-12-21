from datetime import date

import pytest
from fastapi import HTTPException

from app.connectors.research_sources.base import compute_content_hash
from app.domains.sector.audit import audit
from app.domains.sector.connections import lookup
from app.domains.sector.history_service import get_mainlines_compare_payload
from tests.test_theme_history_service import _seed_theme_db

DAY = date(2026, 11, 16)
BASE = "803041k"


@pytest.fixture
def market():
    db = _seed_theme_db()
    try:
        # A thematic index and an industry with the same label and ID, but disjoint members.
        for level, code, label, industry in [
            ("CONCEPT", "SAME", "算力", "半导体"), ("INDUSTRY", "SAME", "算力", "航空航天"),
            ("SUPER", "LARGE", "信息产业", "通信设备"),
        ]:
            db.execute(
                """INSERT INTO sector_member_map (trade_date,level,sector_code,sector_name,symbol)
                   SELECT ?,?,?,?,symbol FROM stock_directory WHERE industry=?""", [DAY, level, code, label, industry],
            )
        for key, themes, names, at, seen, link in [
            ("tag", '["SAME"]', "[]", "05:00", "05:05", "https://example.org/story"),
            ("name", '["算力"]', "[]", "06:00", "06:05", ""),
            ("trade", "[]", '["300308.SZ"]', "06:00", "07:00", "https://[bad"),
            ("late", "[]", '["300308.SZ"]', "06:00", "07:01", ""),
            ("future", "[]", '["300308.SZ"]', "07:01", "07:03", ""),
        ]:
            # These are separate headlines. Each body existed when its own clock was observed.
            fingerprint = compute_content_hash(key)
            published, created = f"{DAY} {at}:00", f"{DAY} {seen}:00"
            db.execute(
                """INSERT INTO intel_raw_items
                   (item_id,trade_date,title,content_hash,url,themes_json,symbols_json,published_at,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?)""",
                [key, DAY, key, fingerprint, link, themes, names, published, created],
            )
            db.execute(
                "INSERT INTO intel_release_times VALUES(?,?,?,?)", [key, fingerprint, published, created]
            )
        yield db
    finally:
        db.close()


def test_only_public_events_linked_to_typed_codes_or_symbols_before_close(market):
    base = audit(market, "CONCEPT", BASE, DAY)
    assert [item["title"] for item in base["events"]] == ["trade"]
    assert base["events"][0]["url"] == ""
    assert base["examples"]["300308.SZ"] == "中际旭创"
    large = next(item for item in base["related"] if item["code"] == "LARGE")
    assert large["overlap"] == 5 and large["mentions"] == [{"event": 0, "symbols": ["300308.SZ"]}]
    reverse = audit(market, "SUPER", "LARGE", DAY)
    assert any(item["code"] == BASE and item["overlap"] == 5 for item in reverse["related"])
    assert [item["title"] for item in reverse["events"]] == ["trade"]
    assert get_mainlines_compare_payload(market, level="SUPER", trade_date=DAY.isoformat())["level"] == "SUPER"
    left = audit(market, "CONCEPT", "SAME", DAY)
    right = audit(market, "INDUSTRY", "SAME", DAY)
    assert [item["title"] for item in left["events"]] == ["tag"]
    assert not right["events"]
    assert not any(item["code"] == "SAME" for item in left["related"])


def test_chain_hypothesis_does_not_imply_member_overlap_or_an_order(market):
    def links(level="CONCEPT", code=BASE, q="", category=None, offset=0):
        return lookup(market, level, code, DAY, category=category, query=q, offset=offset)

    hits = links(category="CONCEPT", q="算力")["related"]
    assert len(hits) == 1
    forward = hits[0]
    assert forward["overlap"] == 0 and not forward["examples"] and not forward["mentions"]
    assert forward["path"] == {"parent": "算力", "child": "光通信", "stage": "COMPONENT", "tier": "核心部件"}
    other = links(code="SAME", category="CONCEPT", q="光通信")["related"]
    assert len(other) == 1 and other[0]["path"] == forward["path"]
    assert links(q="中际旭创", category="SUPER")["related"][0]["code"] == "LARGE"
    assert not links(q="300308", category="SUPER", offset=16)["related"]
    with pytest.raises(HTTPException):
        links(code="光通信")
