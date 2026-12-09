"""Distilled Empirical Playbooks Loader & Anti-Cliche Dual-Perspective Prompt Injector (ADR-006 Phase 3)."""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

_JSON_ARTIFACT_PATH = Path(__file__).resolve().parent / "playbooks_artifact.json"
_YAML_ARTIFACT_PATH = (
    Path(__file__).resolve().parents[4] / "research" / "distill" / "artifacts" / "distilled_playbooks.yaml"
)

_ID_TOKEN_RE = re.compile(r"\b(?:ARB_0[1-5][A-Z0-9_]*|R0\d|R1\d|T[1-7]_[A-Z0-9_]+|G[1-5]_[A-Z0-9_]+|MAIN_UP|CHAOS|CLIMAX|EBB|FREEZE|O2C|PF=[\d.]+|MaxDD|Sharpe)\b")


def _clean_cn_text(text: str) -> str:
    txt = str(text or "").strip()
    txt = _ID_TOKEN_RE.sub("", txt)
    txt = txt.replace("()", "").replace("（ ", "（").replace("  ", " ").strip()
    return txt


@lru_cache(maxsize=1)
def load_distilled_playbooks() -> dict[str, Any]:
    """Load 279-day verified tactical playbooks from bundled JSON (or YAML fallback)."""
    if _JSON_ARTIFACT_PATH.exists():
        try:
            data = json.loads(_JSON_ARTIFACT_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("global_empirical_guardrails"):
                return data
        except Exception:
            pass
    if _YAML_ARTIFACT_PATH.exists():
        try:
            import yaml

            data = yaml.safe_load(_YAML_ARTIFACT_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {
        "global_empirical_guardrails": [
            {
                "title": "情绪周期总闸门",
                "hard_rule": "混沌期与退潮期强制降仓或空仓，高潮一致期只卖不买，主升期聚焦主线核心。",
            },
            {
                "title": "反高开一致性铁律",
                "hard_rule": "严禁在集合竞价无脑追 +6% 以上一致大高开，温和竞价甜区为 +1.0%~+4.5% 真实放量承接。",
            },
            {
                "title": "10天100%异动红线风控",
                "hard_rule": "10日累计涨幅 >= 70% 且逼近严重异动红线时，严禁新开高位接力仓。",
            },
            {
                "title": "分仓压回撤铁律",
                "hard_rule": "单票仓位严禁超过 25%，推荐 4~8 只动态分仓。",
            },
        ],
        "tactics": [],
    }


def _match_relevant_tactics(tactics: list[dict[str, Any]], emotion_stage: str, context_kind: str) -> list[dict[str, Any]]:
    stage = (emotion_stage or "").strip()
    picked: list[dict[str, Any]] = []
    for t in tactics:
        if not isinstance(t, dict):
            continue
        tid = str(t.get("tactic_id") or "")
        if context_kind == "auction" and ("AUCTION" in tid or "EMOTION" in tid or "LEADER" in tid):
            picked.append(t)
        elif stage in ("退潮", "混沌") and ("EMOTION" in tid or "CATALYST" in tid or "WEAK_TO_STRONG" in tid):
            picked.append(t)
        elif bool(t.get("priority_highlight")):
            picked.append(t)
    return picked[:3]


def format_playbooks_prompt_block(emotion_stage: str = "", context_kind: str = "stock") -> str:
    """Render concise pure-Chinese 279-day empirical iron rules + mandatory 4-part output spec."""
    data = load_distilled_playbooks()
    guardrails = data.get("global_empirical_guardrails") or []
    tactics = data.get("tactics") or []

    lines: list[str] = ["【实战验证铁律与全局风控底线（禁止突破）】"]
    for g in guardrails[:5]:
        title = _clean_cn_text(str(g.get("title") or ""))
        rule = _clean_cn_text(str(g.get("hard_rule") or ""))
        if title and rule:
            lines.append(f"- {title}：{rule}")

    rel = _match_relevant_tactics(tactics, emotion_stage, context_kind)
    if rel:
        lines.append("【当前周期重点战术共识与分歧仲裁】")
        for t in rel:
            tname = _clean_cn_text(str(t.get("name") or ""))
            rules = [_clean_cn_text(str(r)) for r in (t.get("consensus_rules") or [])[:2]]
            resolutions = [
                _clean_cn_text(str(c.get("resolution_condition") or ""))
                for c in (t.get("conflict_matrix") or [])[:1]
                if isinstance(c, dict)
            ]
            summary_bits = [b for b in (*rules, *resolutions) if b]
            if tname and summary_bits:
                lines.append(f"- {tname}：{'；'.join(summary_bits)}")

    lines.append(
        "【双视角硬核输出契约（必须严格落实，禁止空洞套话）】\n"
        "1) 明确立场：只准明确给出「做 / 观望 / 回避」之一（退潮期/异动红线/高开一致超6%一律回避或观望）；\n"
        "2) 量化锚定触发价位：给出具体低吸价格区间或次日早盘09:25竞价幅度与量能条件；\n"
        "3) 失效证伪条件：给出明确破位止损价或开盘承接失效条件；\n"
        "4) 反方唱空与核心风险理由：必须站在冷静对手盘视角指出一条最致命风险或伪强破绽。"
    )
    return "\n".join(lines)
