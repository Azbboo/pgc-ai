"""Concise, dated comparisons. Never infer strength for a symbol missing the chosen observation."""

from app.domains.market.pulse_fields import observed
from app.domains.monitor.preferences import Row
from app.domains.research.spec import Scope


def _tag(q: Row) -> str:
    return q.get("name") or q["symbol"][:6]


def _comparison(rows: list[Row], key: str, label: str) -> str:
    good = [r for r in rows if observed(r.get(key)) is not None]
    if not good:
        return ""
    low, high = min(good, key=lambda r: r[key]), max(good, key=lambda r: r[key])
    if len(good) == 1:
        return f"{_tag(low)}{label} {low[key]:+.2f}%。"
    if abs(high[key] - low[key]) < 0.005:
        return f"可比较的 {len(good)} 只股票{label}相近，约 {high[key]:+.2f}%。"
    return (
        f"{label}，{_tag(high)} {high[key]:+.2f}%，{_tag(low)} {low[key]:+.2f}%，"
        f"相差 {high[key] - low[key]:.2f} 个百分点。"
    )


def _one(q: Row, scope: Scope, data: Row) -> str:
    name = _tag(q)
    ma = observed(q.get("ma20"), positive=True)
    flow = observed(q.get("flow"))
    if scope.style == "trend" and ma:
        return f"{name}收盘 {q['close']:.2f} 元，较二十日均价 {(q['close'] / ma - 1) * 100:+.2f}%。"
    peer = next((p for p in data.get("peers", []) if p["symbol"] == q["symbol"]), None)
    if peer and scope.style in ("leader", "industry") and observed(q.get("pct")) is not None:
        return (
            f"{name}当日 {q['pct']:+.2f}%，{peer['industry']}其余 {peer['samples']} 只"
            f"均值 {peer['mean']:+.2f}%。"
        )
    parts = [f"{name}收盘 {q['close']:.2f} 元"]
    if observed(q.get("pct")) is not None:
        parts.append(f"当日 {q['pct']:+.2f}%")
    if flow is not None and "capital" in scope.roles:
        parts.append(f"主力净流入 {flow:+.2f} 亿")
    elif observed(q.get("change5")) is not None:
        parts.append(f"近五日累计 {q['change5']:+.2f}%")
    return "，".join(parts) + "。"


def brief(scope: Scope, data: Row, counter: list[str]) -> str:
    day = data.get("day")
    valid = [q for q in data.get("quotes", []) if observed(q.get("close"), positive=True)]
    if not day or not valid:
        return "所选范围没有可核对的有效收盘，暂不判断涨跌和强弱。"
    info = (
        _one(valid[0], scope, data)
        if len(valid) == 1
        else (
            (_comparison(valid, "change20", "近二十日累计") if scope.style == "trend" else "")
            or _comparison(valid, "pct", "当日涨跌")
            or _comparison(valid, "change5", "近五日累计")
            or "缺少可比较的连续涨跌记录。"
        )
    )
    if len(valid) < len(scope.symbols):
        info += f"有 {len(scope.symbols) - len(valid)} 只缺价，未参与比较。"
    if counter:
        info += counter[0]
    elif scope.challenge:
        info += "本轮未找到明确反证，仍需独立验证原判断。"
    elif scope.method and "method" not in data["issues"]:
        info += f"个人方法当日命中 {len(data['hits'])} 只。"
    return f"{day}　" + info
