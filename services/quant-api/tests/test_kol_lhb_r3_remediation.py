"""Item 72 R3 regressions for ambiguous references, Chinese negation and mixed alias history."""

from app.domains.admin.settings_store import set_setting
from app.domains.intel.clip_parser import _extract_mentions_from_text_offline, _infer_local_stance
from app.domains.kol.rankings_service import get_kol_hot_rankings
from app.domains.review.panoramic.metadata import review_metadata
from app.domains.review.seat_registry import normalize_seat_pattern
from app.domains.review.seat_revisions import KEY
from tests.test_kol_lhb_p0_remediation import DAY, directory, review
from tests.test_kol_lhb_r2_remediation import brief, ingest
from tests.test_kol_lhb_r2_remediation import db as db


def test_r3_topic_separators_on_both_sides_at_collection_and_read(db):
    directory(db)
    examples = [f"【机器人】{sep}板块指数大涨" for sep in "｜|│┃／/—–－-·•：:、，, "]
    examples.extend(["行业 ┃ $机器人$看多", "【机器人】 ｜ 产业链", "题材催化：｜【机器人】"])
    saved = ingest(db, examples[0])
    for i, text in enumerate(examples, 1):
        review(db, i, "300024.SZ", name="机器人", text=text)
    review(db, 40, "300024.SZ", name="机器人", text="【机器人】｜板块指数大涨，300024.SZ 看多")
    review(db, 41, "300024.SZ", name="机器人", text="【机器人】｜分别建仓")
    assert (saved, get_kol_hot_rankings(db)["total_reviews"]) == (0, 2)
    assert all(not _extract_mentions_from_text_offline(db, text) for text in examples)
    assert ingest(db, "【机器人】｜板块指数大涨，300024.SZ 看多") == 1


def test_r3_compound_words_and_modified_negations(db):
    directory(db)
    rows = _extract_mentions_from_text_offline(db, "【机器人】和【中国软件】今日分别建仓一成")
    pair = {r["symbol"]: r["stance"] for r in rows}
    warnings = ["不建议再介入", "不要再抄底", "别再追高", "不要盲目抄底", "切勿轻易参与", "勿继续加仓",
                "不建议随意建仓", "暂不去打板", "慎乱买入", "别强行进场", "不要追着买入"]
    assert (pair, list(map(_infer_local_stance, warnings))) == (
        {"300024.SZ": "BULL", "600536.SH": "BULL"}, ["BEAR"] * len(warnings),
    )
    for compound in "分别 个别 区别 差别 特别 临别 离别 告别 道别 辞别 审慎 谨慎".split():
        assert _infer_local_stance(compound + "建仓一成") == "BULL", compound
    assert _infer_local_stance("分别突破") == "BULL"
    assert _infer_local_stance("别再追高，等分歧低吸") == "PULLBACK"


def test_r3_unrelated_future_revision_leaves_legacy_suppression_and_fingerprint_intact(db):
    day = "2026-12-14"
    legacy = "华泰证券深圳彩田路证券营业部"
    branch = "华鑫证券有限责任公司上海徐汇区瑞平路证券营业部"
    key = normalize_seat_pattern(branch)
    db.execute("""INSERT INTO lhb_seat_aliases
        (alias_id,seat_pattern,normalized_pattern,trader_name,source,is_active,created_at,updated_at)
        VALUES ('legacy',?,?,'彩田路','BUILTIN',FALSE,'2026-12-01','2026-12-15'),
               ('new',?,?,'新名','ADMIN',TRUE,'2026-12-20','2026-12-26')""",
               [legacy, normalize_seat_pattern(legacy), branch, key])
    for sym in ("000555.SZ", "002467.SZ"):
        db.execute("""INSERT INTO intel_lhb_seats
            (trade_date,symbol,side,seat_idx,seat_name,hot_money_tag,buy_yi,net_yi)
            VALUES (?,?,'BUY',1,?,'彩田路',1.33,1.33)""", [day, sym, legacy])

    def evidence():
        meta = review_metadata(db, day)
        result = brief(db, day, metadata=meta)
        stocks = result["dragon_tiger"]["listed_stocks"]
        roles = {s["symbol"]: s["buy_seats"][0]["role_type"] for s in stocks}
        net = next(c["net_yi"] for c in result["capital_camps"]["camps"] if c["camp_key"] == "HOT_HIGH")
        return roles, net, meta.fingerprint

    original = evidence()
    assert original[:2] == ({"000555.SZ": "NORMAL", "002467.SZ": "NORMAL"}, 0)
    history = [dict(alias_id="new", seat_pattern=branch, normalized_pattern=key, tier="S", source="ADMIN",
                    is_active=True, trader_name=label, effective_at=f"2026-12-{d} 00:00:00")
               for d, label in ((20, "旧名"), (26, "新名"))]
    for changes in (history[:1], history):
        set_setting(db, KEY, changes)
        assert evidence() == original
    assert [a["trader_name"] for a in review_metadata(db, DAY).alias_rows if a["is_active"]] == ["旧名"]
