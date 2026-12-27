"""Item 72. Exercise the public read paths against the original and corrected implementations."""

from collections import Counter

import pytest

from app.config import DEFAULT_SCHEMA_PATH, Settings
from app.connectors.kol_forum_sources import KolRawPost
from app.domains.intel.clip_parser import _extract_mentions_from_text_offline, _infer_local_stance
from app.domains.kol import collector_service, repository, scorecard_service
from app.domains.kol.leaderboard_service import get_kol_author_detail, get_recent_kol_reviews
from app.domains.kol.rankings_service import _review_risk_flags, get_kol_hot_rankings
from app.domains.market.lhb_cache import _collect_recent_lhb_rows
from app.domains.review import seat_analytics_service as seats
from app.domains.review.panoramic import briefing
from app.domains.review.panoramic.dragon_tiger import _build_dragon_tiger_section
from app.domains.review.seat_dossier_service import get_seat_dossier
from app.engines.intel_crosscheck import (
    CrowdingVerdict,
    evaluate_clip_mention,
    evaluate_crowding_and_resonance,
)
from app.storage.duckdb_client import DuckDBClient

DAY = "2026-12-25"
SYM = "600001.SH"


@pytest.fixture
def db():
    client = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    try:
        yield client
    finally:
        client.close()


def review(db, index=1, symbol=SYM, author="实盘甲", aid=None, name="测试股份", text="主线", grade="", note=""):
    db.execute(
        """INSERT INTO stock_kol_reviews
           (review_id,trade_date,symbol,stock_name,author_id,author_name,content_hash,published_at,
            stance,summary_text,crosscheck_grade,crosscheck_note)
           VALUES (?,?,?,?,?,?,?,?, 'BULL',?,?,?)""",
        [str(index), DAY, symbol, name, aid, author, str(index), f"{DAY} 10:00:{index:02}", text, grade, note],
    )


def quote(db, day, price, symbol=SYM):
    db.execute(
        """INSERT INTO screener_daily_snapshot
           (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg)
           VALUES (?,?,'测试股份',10,15,8,?,9,2)""", [day, symbol, price],
    )


def test_quote_precedence_per_symbol_and_cutoff(db):
    review(db)
    review(db, 2, "600002.SH")
    quote(db, "2026-12-23", 12)
    quote(db, DAY, 0)
    quote(db, "2026-12-26", 80)
    for day, price in [(DAY, 11), ("2026-12-26", 90)]:
        for symbol in (SYM, "600002.SH"):
            db.execute(
                """INSERT INTO daily_quotes
                   (trade_date,symbol,name,open,high,low,close,prev_close,pct_chg,turnover_yi,
                    vol_mult_5d,ma5,ma10,ma20,boll_up,boll_low)
                   VALUES (?,?,'样本',10,12,9,?,10,1,1,1,1,1,1,1,1)""", [day, symbol, price],
            )
    stocks = get_kol_hot_rankings(db)["stocks"]
    assert {s["symbol"]: s["latest_close"] for s in stocks} == {SYM: 12, "600002.SH": 11}


def test_quote_beyond_200_reviews(db):
    db.execute("""INSERT INTO stock_kol_reviews (review_id,trade_date,symbol,author_name,content_hash,published_at)
        SELECT i, '2026-12-25', cast(600000+i AS VARCHAR)||'.SH', '复盘手', i,
               TIMESTAMP '2026-12-25 12:00:00' + i * INTERVAL 1 SECOND FROM range(205) t(i)""")
    quote(db, DAY, 13, "600000.SH")
    first = get_kol_hot_rankings(db)["stocks"][0]
    assert (first["symbol"], first["latest_close"]) == ("600000.SH", 13)


def test_causal_members_and_secondary_flow_exclude_private_pool(db):
    review(db)
    for code, parent, day in [
        ("normal", "lag1-v1:p", DAY), ("KPLLIB:secret", "lag1-v1:p", DAY),
        ("dirty", "old", DAY), ("future", "lag1-v1:p", "2026-12-26"),
    ]:
        db.execute("""INSERT INTO sector_universe_daily
            (trade_date,level,sector_code,sector_name,parent_sector_id,resonance_score,avg_pct)
            VALUES (?, 'CONCEPT', ?, ?, ?, 80, 3.2)""", [day, code, code, parent])
        db.execute("INSERT INTO theme_members_cache VALUES (?,?,?)", [DAY, code, '["600001.SH"]'])
    db.execute("INSERT INTO theme_members_cache VALUES ('2026-12-26','normal','[]')")
    db.execute("INSERT INTO theme_members_cache VALUES ('2026-12-23','secondary','[\"600001.SH\"]')")
    db.execute("""INSERT INTO theme_daily_flow (trade_date,theme_code,theme_name,pct_chg,zt_cnt)
               VALUES (?, 'secondary','次线', 1, 2), (?, 'KPLLIB:secret','私有', 9, 90)""", [DAY, DAY])
    board = get_kol_hot_rankings(db)
    assert board["stocks"][0]["directions"] == ["normal", "次线"]
    assert {d["direction_name"]: d["sector_gain_pct"] for d in board["directions"]} == {"normal": 3.2, "次线": 1}


def directory(db):
    db.execute("""INSERT INTO stock_directory (symbol,code,name) VALUES
               ('300024.SZ','300024','机器人'),('920670.BJ','920670','数字人'),
               ('300059.SZ','300059','东方财富'),('600536.SH','600536','中国软件'),
               ('000591.SZ','000591','太阳能'),('600001.SH','600001','测试股份')""")


def test_generic_words_require_positive_stock_evidence_even_after_topic_match(db):
    directory(db)

    def parse(text):
        return [m["symbol"] for m in _extract_mentions_from_text_offline(db, text)]
    assert not parse("工业机器人、人形机器人板块，AI数字人概念，中国软件产业链，东方财富网，太阳能方向")
    assert not parse("题材催化：【机器人】概念、数字人，代码13000240")
    for label in ("$机器人$", "【机器人】", "机器人（300024）", "300024.SZ", "机器人(300024)"):
        assert parse("机器人方向调整。" + label + "弱转强") == ["300024.SZ"]
    assert parse("数字人概念，测试股份") == [SYM]


def test_history_recheck_keeps_explicit_stocks_and_does_not_write(db):
    review(db, symbol="300024.SZ", name="机器人", text="创新药、人形机器人产业链")
    review(db, 2, "920670.BJ", name="数字人", text="AI数字人方向")
    review(db, 3, "300024.SZ", name="机器人", text="【机器人】回踩")
    review(db, 4, "920670.BJ", name="数字人", text="观点")
    db.execute("UPDATE stock_kol_reviews SET raw_excerpt='920670.BJ' WHERE review_id='4'")
    board = get_kol_hot_rankings(db)
    assert board["total_reviews"] == 2
    assert {s["reviews"][0]["review_id"] for s in board["stocks"]} == {"3", "4"}
    assert db.fetch_scalar("SELECT COUNT(*) FROM stock_kol_reviews") == 4


@pytest.mark.parametrize("name,text", [
    ("测试股份资讯", "测试股份弱转强"), ("东财人气榜", "测试股份弱转强"), ("复盘手", "人形机器人板块继续走强"),
])
def test_forced_collection_cannot_recreate_noise(db, name, text, monkeypatch):
    directory(db)
    monkeypatch.setattr(collector_service, "get_stock_intel_dossier", lambda *_: {})
    post = KolRawPost("东财股吧", name, name, "", text, "", DAY)
    stats = collector_service.ingest_kol_posts(
        db, [post], default_symbol="300024.SZ", default_stock_name="机器人", force_admit=True, trade_date_iso=DAY,
    )
    assert stats["saved_reviews"] == 0 and stats["skipped_noise"] == 1
    assert not db.fetch_scalar("SELECT count(*) FROM kol_authors WHERE display_name=?", [name])


def test_sql_limit_is_applied_after_excluding_bots_and_renamed_profiles(db):
    db.execute("INSERT INTO kol_authors (author_id,display_name) VALUES ('bot','飞火资讯')")
    review(db, 1, author="资讯猎手")
    review(db, 2, author="真选手")
    for idx, author in enumerate(["公告", "甲快讯", "小秘书", "淘股吧人气热榜", "早报", "东财人气榜",
                                  "晚报", "甲资讯号", "官方", "人气热榜", "冰山冷热资讯"], start=3):
        review(db, idx, author=author)
    review(db, 20, author="旧昵称", aid="bot")
    assert [r["author_name"] for r in get_recent_kol_reviews(db, limit=2)["reviews"]] == ["真选手", "资讯猎手"]
    assert len(repository.list_stock_reviews(db, SYM, anchor_date=DAY)) == 2
    assert get_kol_hot_rankings(db)["total_reviews"] == 2
    assert repository.get_batch_stock_kol_counts(db, [SYM], anchor_date=DAY)[SYM]["real_count"] == 2
    assert get_kol_author_detail(db, "bot") is None


def test_skip_bot_enrollment_scorecards_and_author_ranking(db, monkeypatch):
    db.execute("INSERT INTO kol_authors (author_id, display_name) VALUES ('bot','东信和平资讯')")
    db.execute("INSERT INTO kol_scorecards (author_id, verified_calls) VALUES ('bot',12)")
    review(db, author="东信和平资讯", aid="bot")
    review(db, 2, author="浙江荣泰资讯")
    monkeypatch.setattr(scorecard_service, "_latest_db_trade_date", lambda db: DAY)
    result = scorecard_service.backfill_kol_outcomes_and_scorecards(db)
    assert result["updated_scorecards"] == result["enrolled_authors"] == 0
    assert not repository.get_scorecards_map(db) and not repository.list_authors(db)
    assert db.fetch_scalar("SELECT verified_calls FROM kol_scorecards") == 12


def test_seat_warning_and_crowding_are_independent():
    mild = evaluate_crowding_and_resonance(rank_num=10, lhb_profile="拉萨接盘警示")
    assert mild.signal_code != "CROWDED_WARN"
    for code in ("NEUTRAL", "UNAVAILABLE", "DIVERGENCE_WATCH", "CROWDED_WARN"):
        grade, note = evaluate_clip_mention(
            stance="BULL", pct_chg=0, boards=0, vol_mult=None, lhb_profile="主力兑现派发",
            anomaly_risk="SAFE", meta_pct=0, crowding=CrowdingVerdict(code, "", 20, "neutral", "检验"),
        )
        if code == "CROWDED_WARN":
            assert grade == "一致防坑" and "吹票" in note
        else:
            assert grade == "分歧观察" and "吹票" not in note and "兑现" in note


def test_legacy_neutral_verdict_cleaned_on_read_without_false_dual_flag(db):
    note = "警惕吹票接盘！当前舆情热度温和、筹码关注度未拥挤"
    review(db, grade="一致防坑", note=note)
    row = get_recent_kol_reviews(db)["reviews"][0]
    assert row["crosscheck_grade"] == "分歧观察" and "吹票" not in row["crosscheck_note"]
    assert db.fetch_scalar("SELECT crosscheck_note FROM stock_kol_reviews") == note
    assert not _review_risk_flags({"crosscheck_note": "无吹票风险，尚未过度一致"}, is_beacon=False)
    assert _review_risk_flags({"crosscheck_grade": "一致防坑"}, is_beacon=False) == ["一致过热"]


def test_direction_risk_minimum_share_and_hide_order(db):
    review(db, grade="吹票预警", author="甲")
    review(db, 2, "600002.SH", author="乙")
    assert not get_kol_hot_rankings(db)["directions"][0]["risk_flags"]
    review(db, 3, grade="吹票预警", author="丙")
    assert get_kol_hot_rankings(db)["directions"][0]["risk_flags"] == ["吹票警惕"]
    assert not get_kol_hot_rankings(db, hide_high_risk=True)["directions"]
    for i in range(4, 7):
        review(db, i, "600002.SH")
    assert not get_kol_hot_rankings(db)["directions"][0]["risk_flags"]


def test_distinct_bullish_beacons_required(db):
    for aid in ("one", "two"):
        db.execute("INSERT INTO kol_scorecards (author_id,reliability_tag) VALUES (?, '反向明灯')", [aid])
    review(db, aid="one")
    review(db, 2, aid="one")
    assert not get_kol_hot_rankings(db)["directions"][0]["risk_flags"]
    review(db, 3, aid="two")
    assert get_kol_hot_rankings(db)["directions"][0]["risk_flags"] == ["明灯扎堆"]


def test_stance_cues_and_negations_do_not_leak_across_targets(db):
    assert _infer_local_stance("暂不看空") == "WATCH"
    assert _infer_local_stance("别追高") == "BEAR"
    assert _infer_local_stance("不建议打板") == "BEAR"
    assert _infer_local_stance("虽然退潮，但是这里弱转强反包") == "BULL"
    assert _infer_local_stance("回踩均线买，换手承接") == "PULLBACK"
    assert _infer_local_stance("接盘套人，A杀割肉") == "BEAR"
    directory(db)
    rows = _extract_mentions_from_text_offline(db, "测试股份看高一线，【机器人】必须清仓")
    assert {r["symbol"]: r["stance"] for r in rows} == {SYM: "BULL", "300024.SZ": "BEAR"}
    text = "看多" + "等" * 49 + "测试股份"
    assert _extract_mentions_from_text_offline(db, text)[0]["stance"] == "BULL"


def sample_board():
    stocks = [{"symbol": str(600000 + i), "name": f"公司{i}"} for i in range(57)]
    rows, aliases = [], []
    for i, stock in enumerate(stocks[:20]):
        branch = f"测试营业部甲{i:02}路"
        rows.append({**stock, "seat_name": branch, "buy": 85_000_000, "net_buy": 85_000_000})
        aliases.append({"normalized_pattern": f"测试甲{i:02}路", "trader_name": f"选手{i}"})
    rows.append({**stocks[0], "seat_name": "机构专用", "buy": 80_000_000, "net_buy": 80_000_000})
    return stocks, rows, aliases


def test_daily_stocks_categories_and_trader_denominator():
    stocks, rows, aliases = sample_board()
    result = _build_dragon_tiger_section(DAY, stocks, rows, [], {}, aliases)
    stats = result["summary_stats"]
    assert stats["total_stocks"] == len(result["listed_stocks"]) == 57
    assert stats["active_traders_count"] == len(result["active_traders"]) == 20
    assert stats["high_conf_traders_count"] == sum(t["auth_grade"] == "HIGH" for t in result["active_traders"])
    counts = Counter(s["category"] for s in result["listed_stocks"])
    for field, cat in [("hotmoney_buy", "hotmoney"), ("inst_buy", "inst"), ("lasa_warn", "lasa"), ("suspect_warn", "suspect")]:
        assert stats[field + "_stocks"] == counts[cat]


def test_briefing_never_trims_the_daily_stock_list(db, monkeypatch):
    stocks, rows, _ = sample_board()
    monkeypatch.setattr(briefing, "build_capital_camps", lambda *a, **kw: {"capital_traps": []})
    monkeypatch.setattr(briefing, "build_focus_watchlist", lambda *a, **kw: {})
    result = briefing.briefing_sections(
        db, DAY, mainlines=[], mem_map={}, dir_map={}, snap_by_sym={}, sealed={}, stage_key="",
        space_dragons=[], broken_board_watch=[], broken_boards=[], limit_downs_and_nukes=[],
        deep_retrace_traps=[], lhb_stocks=stocks, lhb_seats=rows,
    )
    assert len(result["dragon_tiger"]["listed_stocks"]) == 57


def seat(db, name, day=DAY, idx=1):
    db.execute("""INSERT INTO intel_lhb_seats
                 (trade_date,symbol,side,seat_idx,seat_name,buy_yi,net_yi)
                 VALUES (?,?,'BUY',?,?,0.8,0.8)""", [day, SYM, idx, name])


def test_full_window_including_oldest_seat_beyond_8000(db):
    seat(db, "早期营业部", "2026-12-23")
    db.execute("""INSERT INTO intel_lhb_seats (trade_date,symbol,side,seat_idx,seat_name,buy_yi,net_yi)
               SELECT ?,?,'BUY',i,'测试营业部'||i,0.5,0.5 FROM range(8001) t(i)""", [DAY, SYM])
    for window in (10, 30, 60):
        rows, count = _collect_recent_lhb_rows(db, Settings(), days=window)
        assert count == 2 and len(rows) == 8002
        assert rows[-1]["seat_name"] == "早期营业部"
    assert get_seat_dossier(db, "早期营业部")["stats"]["total_appearances"] == 1


def test_dossier_and_board_count_same_rows_beyond_36_and_no_future_prices(db):
    quote(db, "2026-12-23", 10)
    quote(db, DAY, 11)
    seat(db, "另一营业部", DAY)  # Keep 12-23 a replay day when the newest LHB date is a live view.
    name = "真实营业部"
    for idx in range(40):
        seat(db, name, "2026-12-23", idx=idx)
    lb = seats.get_seat_leaderboard(db, group_by="branch", verified_only=False)["items"][0]
    report = get_seat_dossier(db, name)
    assert report["stats"]["tracked_next_count"] == lb["tracked_calls"] == 40
    assert report["stats"]["next_win_rate_pct"] == lb["t1_win_rate"] == 100
    for cutoff in ("2026-12-23", "20261223"):
        assert get_seat_dossier(db, name, trade_date=cutoff)["stats"]["tracked_next_count"] == 0
    assert get_seat_dossier(db, name, trade_date="bad-date")["stats"]["total_appearances"] == 0


def test_sample_size_before_win_rate_preserves_small_sample_metrics(db):
    for day, close in [(21, 10), (22, 11), (23, 10), (24, 11)]:
        td = f"2026-12-{day}"
        quote(db, td, close)
        if day < 24:
            seat(db, "多样本营业部", td)
        if day == 21:
            seat(db, "偶发营业部", td, idx=2)
    board = seats.get_seat_leaderboard(db, group_by="branch", verified_only=False)
    assert [(r["tracked_calls"], r["t1_win_rate"]) for r in board["items"]] == [(3, 66.7), (1, 100.0)]


def test_pseudo_seats_excluded_and_active_branches_do_not_claim_a_trader(db):
    pseudo = ["自然人", "中小投资者", "其他自然人", "机构投资者", "机构"]
    branches = [
        "华鑫证券有限责任公司上海徐汇区瑞平路证券营业部", "中信建投上海营口路", "国泰海通北京安贞门",
        "国信深圳互联网分公司", "中信深圳深南中路中信大厦", "平安深圳香蜜湖", "国泰海通连云港巨龙南路",
        "国信深圳红岭中路", "广发广州寺右新马路",
    ]
    for i, name in enumerate(pseudo + branches + ["国信深圳新锐路"]):
        seat(db, name, idx=i)
    emerging = seats.get_emerging_untagged_seats(db)
    assert [r["seat_name"] for r in emerging["items"]] == ["国信深圳新锐路"]
    rows, _, _ = seats._load_window_lhb_rows(db, days=30)
    assert Counter(r["role_type"] for r in rows) == {"BRANCH": 8, "QUANT": 1, "NORMAL": 1}
    assert seats.get_seat_leaderboard(db, verified_only=False)["items"] == []


def test_dated_admin_alias_beats_branch_without_rewriting_previous_day(db):
    branch = "中信建投上海营口路"
    for td in ("2026-12-24", DAY):
        seat(db, branch, td)
    db.execute("""INSERT INTO lhb_seat_aliases
               (alias_id,seat_pattern,normalized_pattern,trader_name,source,created_at,updated_at)
               VALUES ('custom',?,?,'管理员确认','ADMIN','2026-12-24 16:00','2026-12-24 16:00')""", [branch, branch])
    rows, _, _ = seats._load_window_lhb_rows(db, days=30)
    assert [(r["role_type"], r["trader_name"]) for r in rows] == [("HOT", "管理员确认"), ("BRANCH", branch)]
    selected, _ = _collect_recent_lhb_rows(db, Settings(), seat_name="管理员确认")
    assert [r["trade_date"] for r in selected] == [DAY]
    assert get_seat_dossier(db, branch, trade_date="2026-12-24")["stats"]["total_appearances"] == 1


def test_forward_returns_do_not_count_overlapping_daily_bars_twice(db):
    first = "2026-12-23"
    quote(db, first, 10)
    quote(db, DAY, 11)
    db.execute("""INSERT INTO kline_cache (symbol,period,trade_date,open,high,low,close,prev_close,pct_chg)
                  VALUES (?, 'day', ?, 9, 9, 9, 9, 8, 1)""", [SYM, first])
    perf = seats._build_forward_perf_map(db, [SYM, "600002.SH"], first)
    assert perf[(SYM, first)] == (0, 10, None)


def test_stance_avoids_product_shipments_and_failed_entries():
    assert _infer_local_stance("低吸都可能亏钱") == "BEAR"
    assert _infer_local_stance("产品出货量同比增加") == "WATCH"


def test_stance_separates_execution_from_result_and_todays_reversal():
    assert _infer_local_stance("卖出五洲新春，最终累计盈利+4.18%") == "BEAR"
    assert _infer_local_stance("不考虑打板") == "BEAR"
    assert _infer_local_stance("差点拉板，收盘回落八个点") == "BEAR"
    assert _infer_local_stance("昨天封板失败，今天弱转强反包") == "BULL"
    assert _infer_local_stance("别追高，等分歧低吸") == "PULLBACK"
    assert _infer_local_stance("四季度投资止跌回稳") == "WATCH"
    assert _infer_local_stance("继续大单一字") == "BULL"


def test_legacy_theme_fallback_cannot_read_tomorrow_when_live_sources_are_empty(db):
    review(db)
    for day, name in [(DAY, "当时题材"), ("2026-12-26", "未来题材")]:
        db.execute("""INSERT INTO echelon_ladder_daily
                   (trade_date,symbol,name,theme_id,theme_name,board_count,tier_role,drv_class,drv_label,pct_chg,promotion_status)
                   VALUES (?,?,'测试股份','abc',?,1,'','','',1,'')""", [day, SYM, name])
        db.execute("""INSERT INTO theme_rotation_daily
                   (trade_date,theme_id,theme_name,heat_score,sector_gain_pct)
                   VALUES (?,'abc',?,2,5)""", [day, name])
    board = get_kol_hot_rankings(db)
    assert board["stocks"][0]["directions"] == ["当时题材"]
    assert board["directions"][0]["sector_gain_pct"] == 5


def test_amounts_round_after_summing_both_sides_and_average_only_buy_calls(db):
    db.execute("""INSERT INTO intel_lhb_seats (trade_date,symbol,side,seat_idx,seat_name,buy_yi,sell_yi,net_yi)
               VALUES (?,?,'BUY',1,'双向营业部',.50504,0,.50504),
                      (?,?,'SELL',1,'双向营业部',.1,.15004,-.05004)""", [DAY, SYM, DAY, SYM])
    left = seats.get_seat_leaderboard(db, group_by="branch", verified_only=False)["items"][0]
    right = get_seat_dossier(db, "双向营业部")["stats"]
    assert left["avg_buy_wan"] == right["avg_buy_wan"] == 5050.4
    assert left["total_net_yi"] == right["total_net_yi"] == .46


@pytest.mark.parametrize("opening", ["人气位列第 41 名", "排名飙升 12 位"])
def test_r1_low_resonance_corrected_on_read_without_muting_crowded_reviews(db, opening):
    text = opening + "且处于启动/低位换手阶段（量比 1.38 倍），资金关注度初起，优先盯分歧回踩低吸点。"
    original = "警惕吹票接盘！" + text
    symbol = "603232.SH"
    review(db, symbol=symbol, author="ruobing", name="格尔软件", grade="一致防坑", note=original)
    for unrelated in (opening + "，市场预期过于一致", "其他描述且处于启动/低位换手阶段"):
        row = {"crosscheck_grade": "一致防坑", "crosscheck_note": "警惕吹票接盘！" + unrelated}
        assert _review_risk_flags(row, is_beacon=False) == ["一致过热"]
    direct = repository.list_stock_reviews(db, symbol, anchor_date=DAY)[0]
    assert (direct["crosscheck_grade"], direct["crosscheck_note"]) == ("共振关注", text)
    for hide in (False, True):
        stocks = get_kol_hot_rankings(db, hide_high_risk=hide)["stocks"]
        assert [(s["symbol"], s["is_high_risk"], s["risk_flags"]) for s in stocks] == [(symbol, False, [])]
    assert db.fetch_scalar("SELECT crosscheck_note FROM stock_kol_reviews") == original


@pytest.mark.parametrize("as_of", [DAY, "2026-12-27"])
def test_r1_latest_dossier_and_leaderboard_share_undated_dictionary(db, monkeypatch, as_of):
    for day in ("2026-12-10", DAY):
        seat(db, "测试东路营业部", day)
    quote(db, "2026-12-10", 10)
    quote(db, DAY, 11)
    monkeypatch.setattr("app.domains.review.seat_window._load_hotmoney_seat_dict",
                        lambda cfg: [("测试东路", "测试游资", "")])
    leader = seats.get_seat_leaderboard(db, days=10, verified_only=False)["items"][0]
    stats = get_seat_dossier(db, leader["display_name"], trade_date=as_of, days=10)["stats"]
    assert stats["total_appearances"] == leader["appearances"] == 2
    assert stats["tracked_next_count"] == leader["tracked_calls"] == 1
    assert stats["next_win_rate_pct"] == leader["t1_win_rate"] == 100


@pytest.mark.parametrize(("as_of", "industry"), [("2026-12-10", "通信设备"), (DAY, "软件服务")])
def test_r1_industry_at_close_and_historical_dictionary_isolation(db, monkeypatch, as_of, industry):
    historical = "2026-12-10"
    branch = "测试东路营业部"
    for day in (historical, DAY):
        seat(db, branch, day)
    db.execute("""INSERT INTO stock_directory (symbol,code,name,industry,updated_at)
               VALUES (?, '600001', '测试股份', '未来行业', '2026-12-27 08:00:00')""", [SYM])
    db.execute("""INSERT INTO stock_industry_history (symbol,observed_at,industry)
               VALUES (?, '2026-12-10 07:00:00', '通信设备'),
                      (?, '2026-12-10 07:00:01', '软件服务'),
                      (?, '2026-12-25 07:00:01', '未来行业')""", [SYM, SYM, SYM])

    def load(cfg):
        assert as_of == DAY, "historical replay must not read the undated dictionary"
        return [("测试东路", "新近游资", "")]

    monkeypatch.setattr("app.domains.review.seat_window._load_hotmoney_seat_dict", load)
    if as_of == historical:
        assert get_seat_dossier(db, "新近游资", trade_date=as_of)["stats"]["total_appearances"] == 0
    dossier = get_seat_dossier(db, branch, trade_date=as_of)
    assert [(x["industry"], x["count"]) for x in dossier["preferred_industries"]] == [
        (industry, 1 if as_of == historical else 2)
    ]
    assert all(x["industry"] == industry and x["trade_date"] <= as_of for x in dossier["recent_trades"])
