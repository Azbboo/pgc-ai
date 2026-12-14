"""Domain ownership and revocation with actual private DuckDB rows."""

import json

import pytest
from fastapi import HTTPException

from app.config import DEFAULT_SCHEMA_PATH, get_settings
from app.domains.account import capital_summary, theses
from app.domains.research import evidence, memory, memory_facade
from app.domains.research.spec import Scope
from app.domains.review import ledger_facade, plan_facade, plan_versions
from app.domains.trading_agent import copilot_bridge, tool_readers
from app.storage.duckdb_client import DuckDBClient

KEY = "a" * 32
SYMBOL = "600410.SH"


@pytest.fixture
def db():
    connection = DuckDBClient(":memory:", DEFAULT_SCHEMA_PATH)
    try:
        yield connection
    finally:
        connection.close()


def test_confirmed_plan_owns_only_explicitly_linked_versions(db):
    db.execute("INSERT INTO stock_directory(symbol,code,name) VALUES (?,'600410','样本')", [SYMBOL])
    slots = json.dumps([{"symbol": SYMBOL, "trig": 10}])
    db.execute("INSERT INTO user_risk_book(user_id,slots_json,trade_logs_json) VALUES ('me',?,'[]')", [slots])
    db.execute(
        """INSERT INTO user_research_pool(pool_id,user_id,symbol,name,ai_summary_json)
        VALUES ('p','me',?,'样本','{}')""",
        [SYMBOL],
    )
    db.execute("""INSERT INTO agent_proposals(proposal_id,user_id,proposal_type,status) VALUES
        ('draft','me','BATTLE_PLAN_UPSERT','PENDING'), ('done','me','RISK_BOOK_PLAN','ACCEPTED'),
        ('private','other','RISK_BOOK_PLAN','PENDING')""")
    slot = next(p for p in plan_facade.legacy_plans(db, "me") if p["id"] == "slot:0")
    change = plan_versions.ChangePlan(
        event={
            "plan_id": KEY,
            "revision": 0,
            "confirmed": True,
            "action": "save",
            "origin": slot["id"],
            "origin_version": slot["version"],
            "share_origin": True,
            "terms": {
                "symbol": SYMBOL,
                "goal": "验证需求",
                "invalidation": "订单取消",
                "primary": 0,
                "scenarios": [{"label": "核对", "conditions": ["新公告"], "response": "观察"}],
            },
        }
    )
    plan_facade.commit_plan(db, "me", change)
    view = plan_facade.overview(db, "me")
    assert [p["id"] for p in view["confirmed"]] == ["book:" + KEY]
    assert [p["id"] for p in view["unlinked"]] == ["pool:p"]
    assert [p["proposal_id"] for p in view["drafts"]] == ["draft"]
    assert db.fetch_scalar("SELECT slots_json FROM user_risk_book") == slots
    assert plan_facade.plans(db, "other") == []
    plan_facade.commit_plan(
        db,
        "me",
        plan_versions.ChangePlan(
            event={
                "plan_id": KEY,
                "revision": 1,
                "action": "archive",
                "confirmed": True,
            }
        ),
    )
    assert plan_facade.overview(db, "me")["archived"][0]["id"] == "book:" + KEY
    assert [p["action"] for p in plan_facade.plan_history(db, "me", KEY, None)] == ["archive", "save"]


def test_actual_and_paper_books_do_not_count_archive(db):
    cfg = get_settings()
    db.execute("""INSERT INTO user_risk_book(user_id,slots_json,trade_logs_json)
                  VALUES ('me','[]','[{"profit":99999}]')""")
    for mode, qty in [("actual", 100), ("paper", 300)]:
        fill = dict(
            kind="fill",
            symbol=SYMBOL,
            name="样本",
            at="2024-01-10T09:35",
            side="buy",
            quantity=qty,
            price="10",
            fee="0",
        )
        db.execute(
            "INSERT INTO user_trade_journal(user_id,account,seq,payload) VALUES ('me',?,1,?)",
            [mode, json.dumps(fill)],
        )
    leg = dict(occ="", multiplier=1, side="long", quantity="10", price="20", fee="0")
    opening = dict(kind="open", strategy="样本", symbol="NVDA", at="2024-01-10T10:20", legs=[leg])
    db.execute(
        "INSERT INTO user_us_journal(user_id,book_id,seq,payload) VALUES ('me','main',1,?)",
        [json.dumps(opening)],
    )
    db.execute("""INSERT INTO us_option_positions
        (position_id,user_id,underlying,contract_symbol,option_type,strike,expiration,side,entry_price,close_price,status)
        VALUES ('pos','me','SPY','SPY270115C00600000','call',600,'2027-01-15','BUY',1,3,'CLOSED')""")
    real = capital_summary.summary(db, "me", cfg)["books"]
    assert [(b["market"], b["cost"], b["realized"]) for b in real] == [("CN_A", 1000, 0), ("US", 200, 0)]
    paper = ledger_facade.paper(db, "me", cfg)
    assert paper["CN_A"]["items"][0]["cost"] == 3000
    assert paper["US"]["realized"] == 200
    assert ledger_facade.review_archive(db, "me") == [{"profit": 99999}]
    assert ledger_facade.review_archive(db, "other") == []


def test_both_prompt_paths_respect_revocation_identity_and_scope(db):
    def advisor():
        return tool_readers.exec_user_clips_and_memories(db, "me", "stage")["memories"]

    def diagnosis():
        return copilot_bridge._load_top_memories(db, "stage", "me")

    db.execute(
        """INSERT INTO agent_episodic_memories
        (memory_id,scope,user_id,title,emotion_stage,trade_date) VALUES
        (?,'PLATFORM','','old','stage','2024-01-10'),
        ('own','USER','me','private','stage','2024-01-10'),
        ('other','USER','other','foreign','stage','2024-01-10')""",
        [KEY],
    )
    scope = Scope(symbols=[SYMBOL], question="核对公告", memories=[{"key": KEY, "revision": 2}])
    assert not advisor() and not diagnosis()
    theses.set_preferences(db, "me", theses.Preferences(memory=True))
    assert [p["title"] for p in advisor()] == ["old"]
    assert [p["title"] for p in memory_facade.legacy_archive(db, "me")] == ["private"]
    memory.apply(db, "me", memory.Statement(key=KEY, category="plan", content="exact wording"))
    memory.apply(db, "me", memory.Action(key=KEY, revision=1, action="confirm", confirmed=True))
    assert evidence.personal(db, "me", scope)["memories"][0]["content"] == "exact wording"
    assert not advisor() and not diagnosis()
    theses.set_preferences(db, "me", theses.Preferences(revision=1, memory=False))
    assert not memory_facade.legacy_archive(db, "me")
    with pytest.raises(HTTPException) as exc:
        evidence.personal(db, "me", scope)
    assert exc.value.status_code == 409
    theses.set_preferences(db, "me", theses.Preferences(revision=2, memory=True))
    for rev, action in [(2, "disable"), (3, "delete")]:
        memory.apply(db, "me", memory.Action(key=KEY, revision=rev, action=action, confirmed=True))
        assert not advisor() and not diagnosis()
        assert not memory_facade.relevant(db, "me", [SYMBOL])
        with pytest.raises(HTTPException):
            evidence.personal(db, "me", scope)
    assert db.fetch_scalar("SELECT count(*) FROM user_issued_memory_keys") == 1
