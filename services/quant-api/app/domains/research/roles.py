"""Independent, attributable checks. A disagreement is retained instead of forcing a vote."""

from __future__ import annotations

from app.domains.monitor.preferences import Row
from app.domains.research.comparisons import comparisons
from app.domains.research.spec import ROLES, Scope
from app.domains.research.summary import brief

PROMPTS = {
    "general": "复核各项证据是否独立，保留相互矛盾的观察。",
    "fast": "先看当日强弱和量能，日线不能代替盘中成交顺序。",
    "leader": "先比同业和上涨面，核对领先是否只出现在单日。",
    "trend": "先核对二十日均价，再观察较短窗口是否同向。",
    "industry": "区分同业共振和公司披露，检验产业传导是否有原始依据。",
    "quant": "先看样本覆盖与缺失，再核对条件的历史结果。",
    "risk": "先列可能推翻判断的事实，再检查不利情景和替代解释。",
}
ORDER = {
    "fast": ["quant", "capital"],
    "leader": ["industry", "market"],
    "trend": ["quant", "risk"],
    "industry": ["industry", "company"],
    "quant": ["quant"],
    "risk": ["risk"],
}


def quantitative(data: Row) -> tuple[list[str], list[str], list[str]]:
    facts, checks, gaps = [], [], []
    for r in data["quotes"]:
        name = r["name"]
        if not r.get("close"):
            gaps.append(name + " 缺少截止日有效收盘。")
            continue
        parts = [name + f" 收盘 {r['close']:.2f} 元"]
        for key, title, unit in (
            ("pct", "当日", "%"),
            ("change5", "五日累计", "%"),
            ("change20", "二十日累计", "%"),
        ):
            if r.get(key) is not None:
                parts.append(f"{title} {r[key]:+.2f}{unit}")
        if r.get("ma20"):
            parts.append(f"二十日均价 {r['ma20']:.2f} 元")
        if r["amount"]:
            parts.append(f"成交额 {r['amount']:.2f} 亿")
        facts.append("，".join(parts) + "。")
        if r.get("ma20"):
            relation = "上方" if r["close"] > r["ma20"] else "下方" if r["close"] < r["ma20"] else "附近"
            checks.append(f"{name} 收盘位于二十日均价 {r['ma20']:.2f} 元{relation}。")
        else:
            gaps.append(name + " 连续有效日线不足二十根，暂不判断中期方向。")
        if r.get("observed", 0) < r["sessions"]:
            gaps.append(f"{name} 仅 {r['observed']}/{r['sessions']} 日有有效行情。")
    if data["method"]:
        m = data["method"]
        s = m["summary"]
        facts.append(f"个人方法《{m['title']}》第 {m['revision']} 版，原验证区间内完成 {s['samples']} 笔。")
        if "method" in data["issues"]:
            gaps.append("本次方法复核缺少结果。")
        elif data["day"]:
            hits = "、".join(v[:6] for v in data["hits"]) or "无"
            checks.append(f"按原条件和每日名额，所选股票进入当日名单的有 {hits}。")
    return facts, checks, gaps


def risks(data: Row) -> tuple[list[str], list[str], list[str]]:
    facts, checks, gaps = [], [], []
    for r in data["quotes"]:
        name = r["name"]
        if r.get("worst"):
            value, day = r["worst"]
            facts.append(f"{name} 区间内此前最弱一日为 {day}，当日 {value:+.2f}%。")
        else:
            gaps.append(name + " 缺少可对照的下跌样本。")
        if r.get("change5") and r.get("ma20") and (r["close"] - r["ma20"]) * r["change5"] < 0:
            checks.append(name + " 五日涨跌方向与二十日均价位置有分歧，短线和趋势需分开复核。")
        if r.get("pct") and r.get("flow") and r["pct"] * r["flow"] < 0:
            checks.append(name + " 当日涨跌与主力净流向相反，不能以单日价格确认资金态度。")
        peer = next((p for p in data["peers"] if p["symbol"] == r["symbol"]), None)
        if peer and r.get("pct") is not None and r["pct"] < peer["mean"]:
            checks.append(name + " 当日落后于同业样本均值，需复核领先假设。")
    return facts, checks, gaps


def examine(role: str, data: Row) -> tuple[list[str], list[str], list[str]]:
    facts, checks, gaps = [], [], []
    if role == "quant":
        return quantitative(data)
    if role == "risk":
        return risks(data)
    if role == "market":
        r = data["market"]
        if r.get("total") and r["mean"] is not None:
            facts.append(
                f"可比收盘样本 {r['total']} 只，上涨 {r['up']} 只，下跌 {r['down']} 只，等权均值 {r['mean']:+.2f}%。"
            )
            checks.append("等权统计，不能直接代替指数表现。")
    if role == "industry":
        for p in data["peers"][:18]:
            facts.append(
                f"{p['symbol'][:6]} 所在{p['industry']}，其余 {p['samples']} 只均值 {p['mean']:+.2f}%，其中 {p['leader']} 当日 {p['gain']:+.2f}%。"
            )
        if any(not any(p["symbol"] == s for p in data["peers"]) for s in data["symbols"]):
            gaps.append("部分股票缺当日行业成分或可比同业不足两只。")
    if role == "company":
        for r in data["quotes"]:
            values = [
                f"{label} {r[key]:.2f} 倍"
                for key, label in [("pe", "滚动市盈率"), ("pb", "市净率")]
                if r.get(key)
            ]
            if values:
                facts.append(r["name"] + " " + "，".join(values) + "。")
        gaps.append("估值和标题不足以验证经营改善，仍需核查正式披露正文及报告期。")
    if role == "capital":
        for r in data["quotes"]:
            if r.get("flow") is not None:
                facts.append(f"{r['name']} 当日主力净流入 {r['flow']:+.3f} 亿。")
            else:
                gaps.append(r["name"] + " 未取得可核对的资金流。")
    if role == "events":
        facts.extend(f"{e['symbol'][:6]} · {e['title']}" for e in data["events"][:6])
        if not facts:
            gaps.append("所查时间内没有带可靠公开时间的匹配消息，不代表没有新披露。")
    return facts, checks, gaps


def analysis(scope: Scope, data: Row) -> Row:
    roles = scope.roles
    first = ORDER.get(scope.style, [])
    if scope.challenge:
        first = ["risk", *first]
    results = []
    for k in dict.fromkeys([*first, *roles]):
        if k not in roles:
            continue
        try:
            facts, checks, gaps = examine(k, data)
            if k in data["issues"]:
                gaps.append("本次未完成读取，需补查。")
        except (KeyError, ValueError, TypeError, ArithmeticError):
            facts, checks, gaps = [], [], ["本次核验未完成。"]
        results.append(
            {
                "role": k,
                "title": ROLES[k],
                "facts": facts,
                "checks": checks,
                "gaps": gaps or ([] if facts else ["资料不足，暂时无法判断。"]),
            }
        )
    counter = next((r["checks"] for r in results if r["role"] == "risk"), [])
    covered = sum(1 for q in data["quotes"] if q.get("close"))
    total = len(scope.symbols)
    gaps = list(dict.fromkeys(g for r in results for g in r["gaps"]))
    if not data["day"] or covered < total:
        gaps.insert(0, f"有效收盘覆盖 {covered}/{total} 只，缺失部分无法判断。")
    if scope.period and scope.period not in ("日线", "日"):
        gaps.append("行情核验采用未复权日线，不复原盘中成交先后和其他周期细节。")
    if scope.adjustment and scope.adjustment != "未复权":
        gaps.append("本次核验使用未复权日线，请按图表的复权口径核对价位差异。")
    primary = brief(scope, data, counter)
    return {
        "summary": primary,
        "coverage": covered,
        "roles": results,
        "comparisons": comparisons(data, results),
        "counter": counter or ["现有资料未形成明确反证，原判断仍待验证。"],
        "gaps": gaps,
        "frame": PROMPTS.get(scope.style, scope.framework),
        "questions": [
            "原判断依赖哪条可以独立核实的经营事实？",
            "若同业更强，个股领先的依据是否还在？",
            "原定失效条件是否已出现，能否对照区间中的弱势日？",
        ]
        if scope.challenge
        else [],
    }
