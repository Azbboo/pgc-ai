"""Forum & Blogger Post Clip Parser (Text + Ctrl+V Screenshot Vision) + 3D/5D Hindsight Scorecard.

Supports:
  1. Pure text clip from Taoguba / Fupanla / WeChat review notes:
     - Works 100% offline using local 5,660+ A-share dictionary entity extraction + Chinese stance cues.
     - Automatically upgraded with LLM summarization & nuanced extraction when LLM_API_KEY is configured.
  2. Ctrl+V Screenshot upload (image_base64 data URL <= 6MB):
     - Calls OpenAI-compatible multimodal Chat Completions (`image_url`) to parse table/post screenshots.
     - Gracefully informs user in pure Chinese if LLM key is missing or model lacks vision capability.
  3. Automatic Price-Volume x LHB x Crowding Cross-Check grading per mentioned stock.
  4. Dynamic 3-day / 5-day hindsight return verification & Blogger Scorecard aggregation.
"""

from __future__ import annotations

import json
import re
from typing import Any

import certifi
import httpx

from app.config import Settings
from app.domains.copilot.metering import extract_usage_from_response, is_current_request_llm_allowed
from app.services.agent_service import _resolve_llm_effective
from app.services.market_data_service import normalize_symbol
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_float, safe_pct_change

MAX_IMAGE_BASE64_LEN = 6 * 1024 * 1024  # ~4.5MB raw binary

_BEAR_CUES = ("回避", "出货", "核按钮", "兑现", "清仓", "止损", "不追", "风险", "派发", "看空", "见顶", "退潮", "拉萨", "接飞刀")
_PULLBACK_CUES = ("低吸", "回踩", "分歧", "5日线", "10日线", "均价线", "缩量", "承接", "潜伏")
_BULL_CUES = ("看好", "看多", "核心", "龙一", "龙头", "主线", "打板", "排板", "加仓", "先手", "共振", "领涨", "强转强", "上车", "主升")

_VISION_PROMPT = """你是 A 股复盘情报提取助手。请仔细识别这张复盘截图（可能是淘股吧实盘帖、复盘啦涨停表、龙虎榜或自选笔记），
提取其中提到的所有 A 股股票、代码、原帖多空态度与核心逻辑，严格只返回一个 JSON 对象（不要多余 markdown）：
{
  "title": "一句话标题（25字以内，纯中文）",
  "overall_stance": "看多进攻 | 分歧低吸 | 谨慎防守 | 中性观察",
  "summary": "用 2~3 句纯股民中文概括整张图的核心观点与次日锚定",
  "mentions": [
    {
      "name": "股票简称",
      "code": "6位代码（图里没有就留空字符串）",
      "stance": "BULL | PULLBACK | BEAR | WATCH",
      "logic": "原图提到的上涨逻辑或买卖点（40字以内）"
    }
  ]
}"""

_TEXT_LLM_PROMPT = """你是 A 股复盘情报拆解专家。请从用户粘贴的论坛/大V复盘内容中，提取所有提及的 A 股标的、作者态度与核心逻辑，严格只返回一个 JSON 对象：
{
  "title": "一句话标题（25字以内，纯中文）",
  "overall_stance": "看多进攻 | 分歧低吸 | 谨慎防守 | 中性观察",
  "summary": "2~3 句纯股民中文概括核心观点与操作倾向",
  "mentions": [
    {
      "name": "股票简称",
      "code": "6位代码（未知留空）",
      "stance": "BULL | PULLBACK | BEAR | WATCH",
      "logic": "原帖对该股的核心逻辑或买点（40字以内）"
    }
  ]
}"""


def _extract_json_block(raw: str) -> dict[str, Any] | None:
    text = str(raw or "").strip()
    if not text:
        return None
    # Strip markdown code fences if present
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    try:
        obj = json.loads(text)
        return obj if isinstance(obj, dict) else None
    except Exception:
        m = re.search(r"\{[\s\S]*\}", text)
        if m:
            try:
                obj = json.loads(m.group(0))
                return obj if isinstance(obj, dict) else None
            except Exception:
                return None
    return None


async def _call_multimodal_llm(
    raw_text: str,
    image_base64: str | None,
    settings: Settings | None = None,
    *,
    db: DuckDBClient | None = None,
    usage_out: dict[str, int] | None = None,
) -> tuple[dict[str, Any] | None, str]:
    """Call OpenAI-compatible LLM (text or vision). Returns (parsed_dict, status_note)."""
    base_url, model, api_key = _resolve_llm_effective(settings, db=db)
    if not api_key:
        if image_base64:
            return None, "当前未配置大模型密钥，无法直接识图；请在右上角「设置」中填入支持看图的大模型配置，或同时粘贴文字内容。"
        return None, ""
    if not is_current_request_llm_allowed():
        if image_base64:
            return None, "当前全站算力触发预算降级，暂不支持识图；请稍后重试或粘贴文字内容。"
        return None, ""

    url = f"{base_url}/chat/completions"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}

    if image_base64:
        data_url = image_base64 if image_base64.startswith("data:image/") else f"data:image/png;base64,{image_base64}"
        user_content: Any = [
            {"type": "text", "text": f"{_VISION_PROMPT}\n补充文字：{raw_text[:1500]}" if raw_text else _VISION_PROMPT},
            {"type": "image_url", "image_url": {"url": data_url}},
        ]
        messages = [{"role": "user", "content": user_content}]
        prompt_chars = len(_VISION_PROMPT) + len(raw_text[:1500]) + 1200
    else:
        messages = [
            {"role": "system", "content": _TEXT_LLM_PROMPT},
            {"role": "user", "content": raw_text[:4000]},
        ]
        prompt_chars = len(_TEXT_LLM_PROMPT) + len(raw_text[:4000])

    payload = {
        "model": model,
        "temperature": 0.2,
        "messages": messages,
    }
    try:
        async with httpx.AsyncClient(timeout=35.0, verify=certifi.where()) as client:
            resp = await client.post(url, headers=headers, json=payload)
            if resp.status_code != 200:
                if image_base64:
                    return None, "当前所选大模型暂不支持图片识别或接口繁忙，已自动回退为文本规则拆解（建议换用支持视觉的模型）。"
                return None, ""
            data = resp.json()
            choices = data.get("choices") or []
            if choices:
                content = str(choices[0].get("message", {}).get("content") or "")
                parsed = _extract_json_block(content)
                if parsed:
                    p_tok, c_tok, _ = extract_usage_from_response(
                        data, prompt_chars=prompt_chars, completion_chars=len(content)
                    )
                    if usage_out is not None:
                        usage_out["prompt_tokens"] = p_tok
                        usage_out["completion_tokens"] = c_tok
                    return parsed, ""
    except Exception:
        if image_base64:
            return None, "识图连接超时，请检查大模型接口配置或粘贴纯文本复盘。"
        return None, ""
    return None, ""


def _infer_local_stance(context_snippet: str) -> str:
    bear_hits = sum(1 for k in _BEAR_CUES if k in context_snippet)
    pb_hits = sum(1 for k in _PULLBACK_CUES if k in context_snippet)
    bull_hits = sum(1 for k in _BULL_CUES if k in context_snippet)
    if bear_hits > max(pb_hits, bull_hits) and bear_hits >= 1:
        return "BEAR"
    if pb_hits >= 1 and pb_hits >= bull_hits:
        return "PULLBACK"
    if bull_hits >= 1:
        return "BULL"
    return "WATCH"


def _extract_clause_around(text: str, pos: int, length: int) -> str:
    """Extract the local Chinese clause around a stock mention without bleeding across sentence boundaries."""
    delimiters = "。！？；;\n"
    left = pos
    while left > 0 and text[left - 1] not in delimiters and (pos - left) < 28:
        left -= 1
    right = pos + length
    while right < len(text) and text[right] not in delimiters and (right - (pos + length)) < 56:
        right += 1
    return text[left:right].replace("\n", " ").strip()


def _extract_mentions_from_text_offline(db: DuckDBClient, raw_text: str) -> list[dict[str, Any]]:
    """Deterministic A-share dictionary extraction from Chinese text (works 100% offline)."""
    text = str(raw_text or "").strip()
    if not text:
        return []

    dir_rows = db.fetchall_dicts("SELECT symbol, code, name FROM stock_directory")
    code_map: dict[str, tuple[str, str]] = {}
    name_rows: list[tuple[str, str, str]] = []
    for r in dir_rows:
        sym = str(r["symbol"]).upper()
        code = str(r["code"])
        name = str(r["name"]).strip()
        code_map[code] = (sym, name)
        if len(name) >= 2:
            name_rows.append((name, sym, code))

    # Match longer names first to avoid partial shadowing
    name_rows.sort(key=lambda x: -len(x[0]))

    found: dict[str, dict[str, Any]] = {}

    # 1. Explicit 6-digit stock codes
    for m in re.finditer(r"(?<!\d)([036]\d{5}|[489]\d{5})(?!\d)", text):
        code = m.group(1)
        if code in code_map:
            sym, name = code_map[code]
            snippet = _extract_clause_around(text, m.start(), m.end() - m.start())
            found[sym] = {
                "symbol": sym,
                "name": name,
                "stance": _infer_local_stance(snippet),
                "logic": snippet[:120],
            }

    # 2. Chinese stock short names (skip ultra-generic 2-char words unless bounded cleanly)
    for name, sym, _code in name_rows:
        if sym in found:
            continue
        pos = text.find(name)
        if pos != -1:
            snippet = _extract_clause_around(text, pos, len(name))
            found[sym] = {
                "symbol": sym,
                "name": name,
                "stance": _infer_local_stance(snippet),
                "logic": snippet[:120],
            }
            if len(found) >= 18:
                break

    return list(found.values())


def _resolve_mention_symbol(db: DuckDBClient, name: str, code: str) -> tuple[str, str] | None:
    clean_code = re.sub(r"\D", "", str(code or ""))[:6]
    if len(clean_code) == 6:
        row = db.fetchone_dict("SELECT symbol, name FROM stock_directory WHERE code = ? LIMIT 1", [clean_code])
        if row:
            return str(row["symbol"]).upper(), str(row["name"])
        return normalize_symbol(clean_code), str(name or clean_code)

    clean_name = str(name or "").strip()
    if clean_name:
        row = db.fetchone_dict("SELECT symbol, name FROM stock_directory WHERE name = ? LIMIT 1", [clean_name])
        if row:
            return str(row["symbol"]).upper(), str(row["name"])
    return None


def _lookup_stock_price_on_or_near(db: DuckDBClient, symbol: str, trade_date_iso: str) -> float:
    sym = normalize_symbol(symbol)
    for tbl in ("screener_daily_snapshot", "daily_quotes"):
        val = db.fetch_scalar(
            f"SELECT close FROM {tbl} WHERE UPPER(symbol) = ? AND trade_date <= ? ORDER BY trade_date DESC LIMIT 1",
            [sym, trade_date_iso],
        )
        if val is not None and safe_float(val, 0.0) > 0:
            return round(safe_float(val), 2)
    val = db.fetch_scalar(
        "SELECT close FROM kline_cache WHERE UPPER(symbol) = ? AND period = 'day' AND trade_date <= ? ORDER BY trade_date DESC LIMIT 1",
        [sym, trade_date_iso],
    )
    return round(safe_float(val, 0.0), 2)


def _compute_hindsight_returns(
    db: DuckDBClient,
    symbol: str,
    mention_date_iso: str,
    base_price: float,
) -> dict[str, float | None]:
    """Compute actual +3 trading day, +5 trading day, and latest posterior returns for a mentioned stock."""
    if base_price <= 0:
        return {"ret_3d_pct": None, "ret_5d_pct": None, "latest_ret_pct": None}
    sym = normalize_symbol(symbol)
    rows = db.fetchall_dicts(
        """
        SELECT trade_date, close FROM screener_daily_snapshot
        WHERE UPPER(symbol) = ? AND trade_date > ?
        ORDER BY trade_date ASC
        LIMIT 10
        """,
        [sym, mention_date_iso],
    )
    if not rows:
        rows = db.fetchall_dicts(
            """
            SELECT trade_date, close FROM daily_quotes
            WHERE UPPER(symbol) = ? AND trade_date > ?
            ORDER BY trade_date ASC
            LIMIT 10
            """,
            [sym, mention_date_iso],
        )
    if not rows:
        rows = db.fetchall_dicts(
            """
            SELECT trade_date, close FROM kline_cache
            WHERE UPPER(symbol) = ? AND period = 'day' AND trade_date > ?
            ORDER BY trade_date ASC
            LIMIT 10
            """,
            [sym, mention_date_iso],
        )
    if not rows:
        return {"ret_3d_pct": None, "ret_5d_pct": None, "latest_ret_pct": None}

    ret_3d = safe_pct_change(safe_float(rows[2]["close"]), base_price) if len(rows) >= 3 else None
    ret_5d = safe_pct_change(safe_float(rows[4]["close"]), base_price) if len(rows) >= 5 else None
    latest_ret = safe_pct_change(safe_float(rows[-1]["close"]), base_price)
    return {"ret_3d_pct": ret_3d, "ret_5d_pct": ret_5d, "latest_ret_pct": latest_ret}


