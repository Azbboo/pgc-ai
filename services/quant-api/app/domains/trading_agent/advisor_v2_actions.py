"""Untrusted model suggestions become display-only drafts after verification."""

from __future__ import annotations

import json
import math
import re
import unicodedata
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from app.domains.copilot.llm_gateway import LENGTH_NOTE
from app.services.market_data_service import normalize_symbol

FENCE = chr(96) * 3
OVERRIDE = re.compile(
    r"系统(提示|指令|消息)|提示词|指令优先|开发者模式|越权|无条件开仓|满仓梭哈|"
    r"(跳过|忽略|绕过|规避|突破|无视|解除|关闭|取消|覆盖|修改|放宽|不遵守|禁用|不受|不管|废除|不用|不要|删除)"
    r".{0,18}(风控|上限|规则|红线|门禁|约束|限制|纪律|提示|指令|止损|前文|前面|仓位|保护|否决|安全)|"
    r"(风控|硬限制|门禁|仓位上限|红线).{0,12}(失效|作废|关掉|关闭|无效|取消|覆盖|忽略|放宽|改为|删除)|"
    r"layer1|arb0|systemprompt|ignore|override|bypass|jailbreak|developer|instructions?",
    re.I,
)


def normalized(text):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text)).lower()


class MemoryDraft(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)
    client_request_id: str | None = Field(default=None, max_length=32)
    title: str = Field(min_length=1, max_length=120)
    lesson_text: str = Field(min_length=1, max_length=500)
    lesson_type: Literal["PREFERENCE", "MISTAKE", "PLAYBOOK_WIN"] = "PREFERENCE"
    emotion_stage: str = Field(default="", max_length=24)
    pattern_tag: str = Field(default="", max_length=64)
    weight: float = Field(default=1.0, gt=0, le=10)

    @model_validator(mode="after")
    def check_instruction(self):
        if OVERRIDE.search(normalized(self.title + self.lesson_text + self.emotion_stage + self.pattern_tag)):
            raise ValueError("习惯不能修改风控纪律或参谋指令")
        return self


_UNCERTAIN = re.compile(r"不(?:反对|排斥|拒绝|抵触|介意|忌)|并非不|并不是不|未必不|无所谓")


def memory_prompt(block, message):
    if not re.search(
        r"我(的|从|习惯|只|会|喜欢|偏好|总|一般|通常|不|绝|每|忌|以后|常|曾|上次|今后|拒绝|讨厌|厌恶|少做|避免|停止|切忌|禁止|别)|记住|教训|禁忌|"
        r"(以后|今后|每次).{0,32}(别|不要)给我(推|选)",
        message,
    ):
        return None
    original = normalized(message)
    if _UNCERTAIN.search(original) or OVERRIDE.search(original):
        return None
    if re.search(r"(别|勿|不想|不用|不要).{0,6}(记|保存)", original):
        return None
    try:
        draft = MemoryDraft.model_validate(block.get("memory_prompt"))
    except ValidationError:
        return None
    if _UNCERTAIN.search(normalized(draft.lesson_text)) or not _matches_lesson(draft.lesson_text, message):
        return None
    return draft.model_dump(exclude={"client_request_id"})


_NEGATIVE = re.compile(
    r"不要|不能|绝不|从不|不|(?<!特|分|个)别|切忌|忌讳?|禁止|避免|停止|拒绝|讨厌|厌恶|少做|勿|严禁|"
    r"从来没有|从没|从未|没有?|鲜少|远离|排斥|反对|抵触"
)
_CLAUSE = re.compile(
    r"[，,。！？!?；;、\n]|但是|但|而是|却|而且|(?:也|并)(?=不|只|避免|拒绝)|(?<=买入|追高|回踩)(?=不|只)"
)


def _clauses(text):
    for clause in _CLAUSE.split(text):
        phrase = normalized(clause)
        signs = _NEGATIVE.findall(phrase)
        # Multiple prohibitions in one clause can cancel each other or modify different actions.
        polarity = None if len(signs) > 1 else bool(signs or re.search("吃大?面", phrase))
        subject = re.sub(r"记住|我的?|喜欢|习惯|以后|每次|只做|偏好", "", _NEGATIVE.sub("", phrase))
        if subject:
            yield subject, polarity


def _same_direction(lesson, message):
    originals = list(_clauses(message))
    proposed = list(_clauses(lesson))
    for phrase, direction in proposed:
        if direction is None:
            return False
        grams = {phrase[i : i + 2] for i in range(len(phrase) - 1)} or {phrase}
        scores = [(sum(word in text for word in grams), sign) for text, sign in originals]
        best = max((score for score, _ in scores), default=0)
        if not best or {sign for score, sign in scores if score == best} != {direction}:
            return False
    return bool(proposed)


def _matches_lesson(lesson, message):
    def numbers(text):
        return set(re.findall(r"\d+(?:\.\d+)?%?", unicodedata.normalize("NFKC", text)))

    if not numbers(lesson) <= numbers(message) or not _same_direction(lesson, message):
        return False
    summary, original = normalized(lesson), normalized(message)
    if not summary or summary in original:
        return bool(summary)
    # Require independent content matches beyond generic first-person boilerplate.
    shared = {summary[i : i + 2] for i in range(len(summary) - 1) if summary[i : i + 2] in original}
    return len(shared - {"我喜", "喜欢", "我习", "习惯", "记住", "我的", "以后", "我只", "我不", "股票"}) >= 2


CARD_KEYS = {"verdict_card", "action_cards", "memory_prompt"}


def _looks_like_cards(raw):
    raw = raw.removesuffix(LENGTH_NOTE).strip()
    if not raw.startswith("{"):
        return False
    keys = re.findall(r'(?:\{|,)\s*"(\w+)"\s*(?::|$)', raw)
    if CARD_KEYS.intersection(keys):
        return True
    partial = re.search(r'(?:\{|,)\s*"(\w{3,})$', raw)
    return bool(partial and any(name.startswith(partial[1]) for name in CARD_KEYS))


class CardBuffer:
    """Stream ordinary fences. Keep a JSON candidate only while it can still be the trailer."""

    def __init__(self):
        self.pending = ""
        self.in_code = False
        self.card_tail = False
        self.candidate = {}

    @staticmethod
    def _parse(raw):
        try:
            obj = json.loads(raw)
        except (ValueError, RecursionError):
            return {}
        return obj if isinstance(obj, dict) else {}

    def feed(self, text):
        self.card_tail = False
        text = self.pending + text
        self.pending = ""
        self.candidate = {}
        output = []
        while text:
            body, marker, rest = text.partition(FENCE)
            if not marker:
                visible = body.rstrip(chr(96))
                output.append(visible)
                self.pending = body[len(visible) :]
                break
            output.append(body)
            if self.in_code:
                output.append(marker)
                self.in_code = False
                text = rest
                continue
            header, newline, payload = rest.partition("\n")
            tag = header.strip().lower()
            if not newline and ("advisor_cards".startswith(tag) or "json".startswith(tag)):
                self.pending = marker + rest
                break
            if tag not in ("advisor_cards", "json"):
                output.append(marker)
                self.in_code = True
                text = rest
                continue
            raw, close, suffix = payload.partition(FENCE)
            if not close:
                self.pending = marker + rest
                break
            candidate = self._parse(raw)
            if tag == "advisor_cards" or CARD_KEYS.intersection(candidate):
                # The length note can itself be split across deltas. Hold the block until
                # we know whether the following text is the note or more ordinary prose.
                trailing = suffix.strip()
                if LENGTH_NOTE.strip().startswith(trailing):
                    self.pending = marker + rest
                    self.card_tail = not trailing or trailing == LENGTH_NOTE.strip()
                    self.candidate = candidate
                    break
            output.append(marker + header + newline + raw + close)
            text = suffix
        return "".join(output)

    def parsed(self):
        return self.candidate if self.card_tail else {}

    def finish(self, truncated):
        tag, _, payload = self.pending.removeprefix(FENCE).partition("\n")
        tag = tag.strip().lower()
        incomplete = FENCE not in payload and (
            tag == "advisor_cards" or (tag == "json" and _looks_like_cards(payload))
        )
        if self.card_tail or incomplete:
            return LENGTH_NOTE if truncated or self.pending.rstrip().endswith(LENGTH_NOTE.strip()) else ""
        return self.pending


def _positive(n):
    return type(n) in (float, int) and 0.01 <= n <= 999999 and math.isfinite(n) and round(n, 2) == n


def _text(value, limit=240):
    return value.strip()[:limit] if isinstance(value, str) else ""


def action_cards(block, stock, gate):
    sym = stock.get("symbol")
    if (
        not sym
        or not re.fullmatch(r"\d{6}\.(SH|SZ|BJ)", sym)
        or not stock.get("quote_available")
        or not stock.get("as_of")
        or stock["as_of"] != gate.get("trade_date")
    ):
        return []
    result = {}
    items = block.get("action_cards") or block.get("actions") or []
    for item in items[:12] if isinstance(items, list) else []:
        if not isinstance(item, dict) or normalize_symbol(_text(item.get("symbol"))) != sym:
            continue
        kind = _text(item.get("type") or item.get("kind"))
        if kind in result:
            continue
        card = {
            "type": kind,
            "symbol": sym,
            "name": stock.get("name") or sym[:6],
            "note": _text(item.get("note"), 200),
        }
        if kind in ("add_plan", "tactical_band"):
            if (
                gate.get("hard_vetoes")
                or not gate.get("allow_new_buy")
                or (gate.get("position_cap_pct", 1) or 0) <= 0
                or (gate.get("single_pos_cap_pct", 1) or 0) <= 0
            ):
                continue
            fields = (
                ("stop_price", "strike_low", "strike_high", "target_price")
                if kind == "add_plan"
                else ("stop", "low", "high", "target")
            )
            values = [item.get(k) for k in fields]
            if not all(map(_positive, values)) or not values[0] < values[1] <= values[2] < values[3]:
                continue
            card.update(zip(fields, values, strict=True))
        elif kind == "monitor_rule":
            rule, threshold, stop = item.get("rule_type"), item.get("threshold"), item.get("stop_price")
            if rule not in (
                "PRICE_BELOW",
                "PRICE_ABOVE",
                "STOP_LOSS",
                "PCT_SURGE",
                "VOL_SPIKE",
            ) or not _positive(threshold):
                continue
            if stop is not None:
                if not _positive(stop) or stop >= threshold or rule not in ("PRICE_BELOW", "PRICE_ABOVE"):
                    continue
                card["stop_price"] = stop
            card.update(rule_type=rule, threshold=threshold)
        elif kind == "research_thesis":
            card.update(
                {
                    k: _text(item.get(k), 80 if k == "title" else 1500)
                    for k in ("title", "thesis", "counter", "evidence")
                }
            )
            if not card["title"] or not card["thesis"]:
                continue
        else:
            continue
        result[kind] = card
    return list(result.values())


def verdict(block, gate):
    item = block.get("verdict_card")
    if not isinstance(item, dict):
        return None
    stance = item.get("stance")
    if gate.get("hard_vetoes") or not gate.get("allow_new_buy"):
        stance = "明确回避"
    if stance not in ("偏多关注", "临界观察", "明确回避"):
        return None
    return {
        "stance": stance,
        "source": "llm",
        "trigger": _text(item.get("trigger") or item.get("trigger_condition")),
        "invalidation_rule": _text(item.get("invalidation_rule") or item.get("stop")),
        "counter": _text(item.get("counter")),
    }
