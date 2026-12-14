"""On-demand, zero-credit counterchecks for a proposed plan, with an immutable receipt."""

from app.domains.monitor.preferences import Row, stamp, utcnow
from app.domains.research import evidence, roles
from app.domains.research.spec import Scope
from app.storage.duckdb_client import DuckDBClient


def check(db: DuckDBClient, owner: str, terms: Row) -> Row:
    scope = Scope(symbols=[terms["symbol"]], question="核对前提和同业竞争", depth="deep", challenge=True)
    now = utcnow()
    result: Row = {"at": stamp(now), "day": None, "counter": [], "gaps": [], "failures": [], "checks": []}
    scenario = terms["scenarios"][terms["primary"]]
    result["checks"] = ["失效前提　" + terms["invalidation"]]
    if len(terms["scenarios"]) == 1:
        result["checks"].append("只有一条情景，请考虑不符合条件时如何处理。")
    try:
        snapshot = evidence.gather(db, owner, scope, now)
        review = roles.analysis(scope, snapshot)
        result.update(day=snapshot["day"], gaps=review["gaps"])
        for role in review["roles"]:
            if role["role"] == "risk":
                result["failures"] = role["facts"]
                result["counter"] = list(role["checks"])
            if role["role"] == "industry" and role["facts"]:
                result["checks"].extend(role["facts"][:1])
        quote = next(iter(snapshot["quotes"]), {})
        price = quote.get("close")
        if price and scenario.get("stop") and price <= scenario["stop"]:
            result["counter"].insert(0, f"最近有效收盘 {price:.2f} 元，已在防守价或其下方。")
        if price and scenario.get("target") and price >= scenario["target"]:
            result["counter"].insert(0, f"最近有效收盘 {price:.2f} 元，已达到目标价，请核对计划时点。")
        if not price:
            result["counter"].insert(0, "缺少这只股票的有效收盘，无法核对计划中的价位。")
        elif not result["counter"]:
            result["counter"] = review["counter"]
    except Exception:
        result["counter"] = ["暂时缺少可交叉核对的资料，无法判断。"]
        result["gaps"].append("本次未完成行情和同业核验，请稍后复核。")
    return result
