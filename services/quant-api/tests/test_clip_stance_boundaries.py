"""PGC-B28 regression tests: buy-side negation boundaries & KOL collector paths."""

from __future__ import annotations

import pytest

from app.domains.intel.clip_parser import _extract_mentions_from_text_offline, _infer_local_stance
from app.domains.kol.collector_service import KolRawPost, ingest_kol_posts
from tests.test_kol_lhb_p0_remediation import DAY, directory
from tests.test_kol_lhb_r2_remediation import db as db


@pytest.mark.parametrize(
    "text",
    [
        "这个别建仓",
        "这两个别建仓",
        "这个别低吸",
        "这两个别低吸",
        "别再去打板",
        "不要再去抄底",
        "不要再 去抄底",
        "那个别追高",
        "几个别加仓",
        "哪个别介入",
        "每个别盲目去抄底",
        "别继续去追涨",
    ],
)
def test_explicit_buy_negations_classify_as_bear(text: str):
    assert _infer_local_stance(text) == "BEAR", text


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("个别建仓", "BULL"),
        ("今日个别建仓一成", "BULL"),
        ("分别建仓", "BULL"),
        ("特别看好", "BULL"),
        ("个别低吸", "PULLBACK"),
        ("别再追高，等分歧低吸", "PULLBACK"),
        ("不看空", "WATCH"),
        # Sell-side disambiguation must remain completely unchanged.
        ("这个别卖出", "BEAR"),
        ("不要再卖出了", "BEAR"),
    ],
)
def test_false_positives_and_sell_side_preserved(text: str, expected: str):
    assert _infer_local_stance(text) == expected, text


def test_no_cross_punctuation_cross_line_or_cross_stock_bleed(db):
    directory(db)
    db.execute(
        "INSERT OR REPLACE INTO stock_directory (symbol, code, name, industry, market) VALUES "
        "('300750.SZ', '300750', '宁德时代', '电池', 'SZ'), "
        "('600519.SH', '600519', '贵州茅台', '白酒', 'SH')"
    )
    assert _infer_local_stance("这个别\n建仓一成") == "BULL"
    assert _infer_local_stance("这个别，建仓一成") == "BULL"
    rows = _extract_mentions_from_text_offline(db, "宁德时代别再去打板，贵州茅台分别建仓一成")
    stances = {r["symbol"]: r["stance"] for r in rows}
    assert stances == {"300750.SZ": "BEAR", "600519.SH": "BULL"}


def test_kol_collector_per_stock_and_full_text_fallback(db):
    directory(db)
    db.execute(
        "INSERT OR REPLACE INTO stock_directory (symbol, code, name, industry, market) VALUES "
        "('300750.SZ', '300750', '宁德时代', '电池', 'SZ'), "
        "('600519.SH', '600519', '贵州茅台', '白酒', 'SH')"
    )
    posts = [
        KolRawPost(
            source_platform="淘股吧",
            source_url="https://example.invalid/b28-multi-1",
            author_name="复盘样本甲",
            author_handle="sample_a",
            title="早盘计划",
            content="宁德时代这个别建仓，贵州茅台今日个别建仓一成",
            published_at=f"{DAY} 09:10:00",
        ),
        KolRawPost(
            source_platform="淘股吧",
            source_url="https://example.invalid/b28-fallback-bear",
            author_name="复盘样本乙",
            author_handle="sample_b",
            title="单股跟踪",
            content="节奏偏弱，不要再 去抄底",
            published_at=f"{DAY} 09:15:00",
        ),
        KolRawPost(
            source_platform="淘股吧",
            source_url="https://example.invalid/b28-fallback-pullback",
            author_name="复盘样本丙",
            author_handle="sample_c",
            title="单股跟踪2",
            content="承接尚可，个别低吸即可",
            published_at=f"{DAY} 09:20:00",
        ),
    ]
    res_multi = ingest_kol_posts(db, [posts[0]], trade_date_iso=DAY, force_admit=True)
    res_fb1 = ingest_kol_posts(
        db,
        [posts[1]],
        default_symbol="300750.SZ",
        default_stock_name="宁德时代",
        trade_date_iso=DAY,
        force_admit=True,
    )
    res_fb2 = ingest_kol_posts(
        db,
        [posts[2]],
        default_symbol="600519.SH",
        default_stock_name="贵州茅台",
        trade_date_iso=DAY,
        force_admit=True,
    )
    assert (res_multi["saved_reviews"], res_fb1["saved_reviews"], res_fb2["saved_reviews"]) == (2, 1, 1)
    saved = db.fetchall_dicts(
        "SELECT source_url, symbol, stance FROM stock_kol_reviews ORDER BY source_url, symbol"
    )
    by_key = {(r["source_url"], r["symbol"]): r["stance"] for r in saved}
    assert by_key[("https://example.invalid/b28-multi-1", "300750.SZ")] == "BEAR"
    assert by_key[("https://example.invalid/b28-multi-1", "600519.SH")] == "BULL"
    assert by_key[("https://example.invalid/b28-fallback-bear", "300750.SZ")] == "BEAR"
    assert by_key[("https://example.invalid/b28-fallback-pullback", "600519.SH")] == "PULLBACK"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("宁德时代，这个别建仓，贵州茅台可以建仓", {"300750.SZ": "BEAR", "600519.SH": "BULL"}),
        ("宁德时代，这个别建仓，贵州茅台，分别建仓", {"300750.SZ": "BEAR", "600519.SH": "BULL"}),
        ("宁德时代这个别建仓、贵州茅台分别建仓", {"300750.SZ": "BEAR", "600519.SH": "BULL"}),
        ("宁德时代这个别建仓\r贵州茅台分别建仓", {"300750.SZ": "BEAR", "600519.SH": "BULL"}),
        ("宁德时代这个别建仓：贵州茅台可以建仓", {"300750.SZ": "BEAR", "600519.SH": "BULL"}),
        ("宁德时代这个别建仓.贵州茅台可以建仓", {"300750.SZ": "BEAR", "600519.SH": "BULL"}),
        ("宁德时代可以建仓、贵州茅台这个别建仓", {"300750.SZ": "BULL", "600519.SH": "BEAR"}),
        ("宁德时代、贵州茅台今日分别建仓一成", {"300750.SZ": "BULL", "600519.SH": "BULL"}),
    ],
)
def test_p1_08_multi_stock_clause_slicing_and_collector_persistence(db, text, expected):
    directory(db)
    db.execute(
        "INSERT OR REPLACE INTO stock_directory (symbol, code, name, industry, market) VALUES "
        "('300750.SZ', '300750', '宁德时代', '电池', 'SZ'), "
        "('600519.SH', '600519', '贵州茅台', '白酒', 'SH')"
    )
    rows = _extract_mentions_from_text_offline(db, text)
    assert {r["symbol"]: r["stance"] for r in rows} == expected
    post = KolRawPost(
        source_platform="淘股吧",
        source_url=f"https://example.invalid/p1-08-{abs(hash(text))}",
        author_name="复盘样本丁",
        author_handle="sample_d",
        title="分股验证",
        content=text,
        published_at=f"{DAY} 09:30:00",
    )
    res = ingest_kol_posts(db, [post], trade_date_iso=DAY, force_admit=True)
    assert res["saved_reviews"] == 2
    saved = db.fetchall_dicts(
        "SELECT symbol, stance FROM stock_kol_reviews WHERE source_url = ?",
        [post.source_url],
    )
    assert {r["symbol"]: r["stance"] for r in saved} == expected


@pytest.mark.parametrize(
    ("text", "ningde", "maotai", "huasheng"),
    [
        ("看好宁德时代，贵州茅台这个别建仓", "BULL", "BEAR", None),
        ("不要买入宁德时代，贵州茅台继续持有", "BEAR", "BULL", None),
        ("看好宁德时代、贵州茅台这个别建仓", "BULL", "BEAR", None),
        ("看好宁德时代、贵州茅台，华胜天成这个别建仓", "BULL", "BULL", "BEAR"),
        ("不要买入华胜天成，宁德时代、贵州茅台继续持有", "BULL", "BULL", "BEAR"),
        ("华胜天成这个别建仓，宁德时代、贵州茅台今日分别建仓一成", "BULL", "BULL", "BEAR"),
        ("宁德时代、贵州茅台今日分别建仓一成，华胜天成这个别建仓", "BULL", "BULL", "BEAR"),
    ],
)
def test_r2_group_predicates_and_ingest_payload(db, monkeypatch, text, ningde, maotai, huasheng):
    _check_group_payload(db, monkeypatch, text, ningde, maotai, huasheng)


@pytest.mark.parametrize(
    ("text", "third"),
    [
        ("看好宁德时代、贵州茅台，两只都不要买入", None),
        ("看好宁德时代、贵州茅台，但这两个别建仓", None),
        ("看好宁德时代、贵州茅台、华胜天成，三只都不要买入", "BEAR"),
        ("看好宁德时代、贵州茅台，这几只别再追涨", None),
        ("看好宁德时代、贵州茅台，几只都不要买入", None),
        ("看好宁德时代、贵州茅台均不要建仓", None),
        ("看好宁德时代、贵州茅台，都不要买入", None),
        ("看好宁德时代、贵州茅台都别建仓", None),
        ("看好宁德时代、贵州茅台，两只都不要买入，华胜天成继续持有", "BULL"),
        ("华胜天成继续持有，看好宁德时代、贵州茅台，两只都不要买入", "BULL"),
    ],
)
def test_r3_regression_plural_decision(db, monkeypatch, text, third):
    _check_group_payload(db, monkeypatch, text, "BEAR", "BEAR", third)


@pytest.mark.parametrize(
    ("text", "first", "second", "third"),
    [
        ("看好宁德时代和贵州茅台，两只都不要买入", "BEAR", "BEAR", None),
        ("看好宁德时代、贵州茅台这个别建仓", "BULL", "BEAR", None),
        ("看好华胜天成，宁德时代、贵州茅台两只都不要买入", "BEAR", "BEAR", "BULL"),
        ("看好华胜天成，宁德时代、贵州茅台都别建仓", "BEAR", "BEAR", "BULL"),
        ("看好宁德时代、贵州茅台这个别建仓，等两个交易日", "BULL", "BEAR", None),
        ("宁德时代、贵州茅台今日分别建仓一成", "BULL", "BULL", None),
        ("看好宁德时代、贵州茅台这个别卖出", "BULL", "BEAR", None),
    ],
)
def test_r3_group_controls(db, monkeypatch, text, first, second, third):
    _check_group_payload(db, monkeypatch, text, first, second, third)


@pytest.mark.parametrize(
    ("text", "first", "second"),
    [
        ("看好宁德时代，贵州茅台这两个交易日不要买入", "BULL", "BEAR"),
        ("不要买入宁德时代，贵州茅台接下来两个交易日继续持有", "BEAR", "BULL"),
        ("看好宁德时代，贵州茅台未来两个月不要买入", "BULL", "BEAR"),
        ("看好宁德时代，贵州茅台未来两个月都不要买入", "BULL", "BEAR"),
        ("看好宁德时代，贵州茅台这两天都不要买入", "BULL", "BEAR"),
        ("看好宁德时代，贵州茅台这两个目标价都不要买入", "BULL", "BEAR"),
        ("看好宁德时代，贵州茅台两只基金都不要买入", "BULL", "BEAR"),
    ],
)
def test_r4_regression_non_stock_count(db, monkeypatch, text, first, second):
    _check_group_payload(db, monkeypatch, text, first, second, None)


@pytest.mark.parametrize(
    "unit",
    ["日", "天", "周", "星期", "月", "季", "季度", "年", "小时", "分钟", "板", "成", "次", "点",
     "倍", "亿", "万", "元", "%", "％", " 交易日", "交易周", "百分点"],
)
def test_r4_regression_measure_units(db, monkeypatch, unit):
    _check_group_payload(db, monkeypatch, f"看好宁德时代，贵州茅台这两个{unit}不要买入", "BULL", "BEAR", None)


@pytest.mark.parametrize(
    ("text", "first", "second"),
    [
        ("看好宁德时代，贵州茅台这两天不要买入", "BULL", "BEAR"),
        ("不要买入宁德时代，贵州茅台接下来三个交易日继续持有", "BEAR", "BULL"),
        ("看好宁德时代、贵州茅台，这两个不要买入", "BEAR", "BEAR"),
        ("看好宁德时代、贵州茅台，这两只股票都别建仓", "BEAR", "BEAR"),
        ("看好宁德时代、贵州茅台，两只都不要买入，等两个交易日", "BEAR", "BEAR"),
    ],
)
def test_r4_time_and_stock_controls(db, monkeypatch, text, first, second):
    _check_group_payload(db, monkeypatch, text, first, second, None)


def _check_group_payload(db, monkeypatch, text, ningde, maotai, huasheng):
    from app.domains.kol import collector_service

    db.execute(
        "INSERT OR REPLACE INTO stock_directory (symbol, code, name) VALUES "
        "('300750.SZ','300750','宁德时代'), ('600519.SH','600519','贵州茅台'), "
        "('600410.SH','600410','华胜天成')"
    )
    expected = {"300750.SZ": ningde, "600519.SH": maotai}
    if huasheng:
        expected["600410.SH"] = huasheng
    rows = _extract_mentions_from_text_offline(db, text)
    payloads = []
    monkeypatch.setattr(collector_service, "insert_review_if_new", lambda _, row: payloads.append(row) or True)
    post = KolRawPost(
        source_platform="淘股吧", source_url="https://example.invalid/r2", author_name="复盘样本",
        author_handle="sample", title="早盘计划", content=text, published_at=f"{DAY} 09:30:00",
    )
    result = ingest_kol_posts(db, [post], trade_date_iso=DAY, force_admit=True)
    assert result["saved_reviews"] == len(payloads) == len(expected)
    assert [{r["symbol"]: r["stance"] for r in batch} for batch in (rows, payloads)] == [expected, expected]
