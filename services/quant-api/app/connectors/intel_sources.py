"""Dual-Track Intelligence Data Connectors (PGC-AI v5.0):

Track A (Primary Stable Foundation):
  MeoZ official structured intelligence endpoints:
    - `hotstock` (all-market hot popularity rankings)
    - `longhubang_stock` / `longhubang_seat` / `longhubang_hot_money` (isolated history channel)
    - `theme_reason` (limit-up catalyst logic)
    - `news` (real-time catalyst flash)
    - `anomaly_forecast` (10D/30D regulatory anomaly redline forecast)

Track B (Lightweight Public Community Adapters with Circuit Breakers):
  - `TaogubaPublicAdapter`: public read-only hot-stock popularity list
  - `FupanlaPublicAdapter`: public read-only board/limit summary
  Strictly public, short timeout (4.5s), rate-limited with 180s failure cooldown,
  never bypasses auth/paywalls/CAPTCHAs, degrades gracefully to empty list on error.
"""

from __future__ import annotations

import hashlib
import logging
import re
import time
from typing import Any

import certifi
import httpx

from app.config import Settings, get_settings
from app.connectors.meoz_adapter import MeoZError, get_meoz_adapter
from app.services.market_data_service import normalize_symbol
from app.utils.math_safe import safe_float

logger = logging.getLogger("pgc_ai.intel_sources")

# Well-known A-share seat classification heuristics (zero config out-of-the-box)
_RETAIL_QUANT_KEYWORDS = (
    "拉萨",
    "东方财富证券股份",
    "量化",
    "中金上海分公司",
    "华鑫上海分公司",
    "瑞银证券上海",
    "高盛",
)

_NORTHBOUND_KEYWORDS = (
    "沪股通专用",
    "深股通专用",
    "陆股通",
)

_INSTITUTION_KEYWORDS = (
    "机构专用",
)

_KNOWN_HOT_MONEY_SEATS: list[tuple[str, str]] = [
    ("大连黄河路", "陈小群"),
    ("宁波桑田路", "桑田路"),
    ("北京呼家楼", "呼家楼"),
    ("深圳益田路", "欢乐海岸系"),
    ("深圳福华一路", "六一中路"),
    ("上海溧阳路", "孙哥"),
    ("杭州庆春路", "章盟主"),
    ("上海江苏路", "章盟主"),
    ("西安朱雀大街", "方新侠"),
    ("南京太平南路", "作手新一"),
    ("成都南北一环", "成都系"),
    ("佛山季华六路", "佛山系"),
    ("余哥", "余哥"),
    ("消闲派", "消闲派"),
    ("炒股养家", "炒股养家"),
    ("上海宛平南路", "炒股养家"),
    ("上海漕溪北路", "炒股养家"),
    ("北京中关村大街", "中关村系"),
    ("上塘路", "上塘路"),
    ("杭州上塘路", "上塘路"),
    ("宁波解放南路", "解放南路"),
    ("上海武定路", "武定路"),
]


def classify_lhb_seat(seat_name: str, api_hot_tag: str = "") -> tuple[str, str]:
    """Classify an LHB brokerage seat into (seat_category, display_tag) in pure trader Chinese."""
    name = str(seat_name or "").strip()
    tag = str(api_hot_tag or "").strip()

    if any(k in name for k in _INSTITUTION_KEYWORDS):
        return "INSTITUTION", tag or "机构专用"
    if any(k in name for k in _NORTHBOUND_KEYWORDS):
        return "NORTHBOUND", tag or "北向通道"
    if any(k in name for k in _RETAIL_QUANT_KEYWORDS):
        if "拉萨" in name or "东方财富" in name:
            return "RETAIL_QUANT", tag or "拉萨散户席位"
        return "RETAIL_QUANT", tag or "量化/一日游席位"

    if tag and tag not in ("-", "—", "无", "普通营业部"):
        return "HOT_MONEY", tag

    for keyword, alias in _KNOWN_HOT_MONEY_SEATS:
        if keyword in name:
            return "HOT_MONEY", alias

    return "NORMAL", ""


def _pick_first(row: dict[str, Any], keys: tuple[str, ...], default: Any = None) -> Any:
    for k in keys:
        if k in row and row[k] not in (None, ""):
            return row[k]
    return default


def _to_yi(raw_val: Any) -> float:
    """Convert raw RMB amount (either yuan or wan) safely to 亿元."""
    val = safe_float(raw_val, 0.0)
    if abs(val) >= 1e5:
        return round(val / 1e8, 3)
    return round(val, 3)


def _extract_6digit_code(raw: str) -> str:
    m = re.search(r"\b([036]\d{5}|[489]\d{5})\b", str(raw or ""))
    return m.group(1) if m else ""


class MeoZIntelFetcher:
    """Fetches structured intelligence from official MeoZ endpoints with strict channel isolation."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def fetch_hot_stocks(self, trade_date_iso: str) -> list[dict[str, Any]]:
        if not self.settings.has_meoz_api_key():
            return []
        td_compact = trade_date_iso.replace("-", "")
        ad = get_meoz_adapter(self.settings)
        try:
            rows = ad.query("hotstock", params={"tradedate": td_compact}, task_id=f"intel-hot-{td_compact}")
        except MeoZError:
            try:
                rows = ad.query("hotstock", params={}, task_id=f"intel-hot-latest-{td_compact}")
            except MeoZError:
                return []
        finally:
            ad.close()

        dedup: dict[str, dict[str, Any]] = {}
        for idx, r in enumerate(rows):
            raw_sym = str(_pick_first(r, ("symbol", "ts_code", "code", "stock_code"), ""))
            sym = normalize_symbol(raw_sym)
            if len(sym) < 6 or not _extract_6digit_code(sym.split(".")[0]):
                continue
            code = sym.split(".")[0]
            name = str(_pick_first(r, ("name", "stock_name", "sec_name"), code))[:32]
            raw_rank = max(1, int(safe_float(_pick_first(r, ("rank", "hot_rank", "rank_num", "order"), idx + 1), idx + 1)))
            rank_chg = int(safe_float(_pick_first(r, ("rank_change", "change", "rank_chg", "chg_rank"), 0), 0))
            heat_score = round(safe_float(_pick_first(r, ("hot_value", "heat", "score", "popularity"), max(10, 100 - idx)), 0.0), 1)
            tag = str(_pick_first(r, ("tag", "concept", "reason", "hot_tag", "source"), ""))[:64]
            prev = dedup.get(sym)
            if prev is None or (raw_rank, -heat_score) < (prev["_raw_rank"], -prev["heat_score"]):
                dedup[sym] = {
                    "source": "meoz_hot",
                    "source_label": "全网人气榜",
                    "symbol": sym,
                    "code": code,
                    "name": name,
                    "_raw_rank": raw_rank,
                    "rank_change": rank_chg,
                    "heat_score": heat_score,
                    "heat_tag": tag,
                }
        ordered = sorted(dedup.values(), key=lambda x: (x["_raw_rank"], -x["heat_score"]))[:60]
        return [
            {
                "source": item["source"],
                "source_label": item["source_label"],
                "symbol": item["symbol"],
                "code": item["code"],
                "name": item["name"],
                "rank_num": rank_idx,
                "rank_change": item["rank_change"],
                "heat_score": item["heat_score"],
                "heat_tag": item["heat_tag"],
            }
            for rank_idx, item in enumerate(ordered, start=1)
        ]

    def fetch_lhb_bundle(self, trade_date_iso: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Fetch daily LHB summary + brokerage seats + hot-money tags on isolated history endpoint."""
        if not self.settings.has_meoz_api_key():
            return [], []
        td_compact = trade_date_iso.replace("-", "")
        ad = get_meoz_adapter(self.settings)
        summary_rows: list[dict[str, Any]] = []
        seat_rows: list[dict[str, Any]] = []
        hot_money_map: dict[str, str] = {}
        try:
            try:
                hm_raw = ad.query(
                    "longhubang_hot_money",
                    params={"tradedate": td_compact},
                    task_id=f"intel-lhb-hm-{td_compact}",
                    force_history=True,
                )
                for h in hm_raw:
                    sname = str(_pick_first(h, ("seat_name", "dept_name", "exalter", "org_name"), "")).strip()
                    htag = str(_pick_first(h, ("hot_money", "hot_money_name", "tag", "alias", "name"), "")).strip()
                    if sname and htag:
                        hot_money_map[sname] = htag
            except MeoZError:
                pass

            try:
                stock_raw = ad.query(
                    "longhubang_stock",
                    params={"tradedate": td_compact},
                    task_id=f"intel-lhb-st-{td_compact}",
                    force_history=True,
                )
            except MeoZError:
                stock_raw = []

            try:
                seat_raw = ad.query(
                    "longhubang_seat",
                    params={"tradedate": td_compact},
                    task_id=f"intel-lhb-seat-{td_compact}",
                    force_history=True,
                )
            except MeoZError:
                seat_raw = []
        finally:
            ad.close()

        for r in stock_raw:
            raw_sym = str(_pick_first(r, ("symbol", "ts_code", "code"), ""))
            sym = normalize_symbol(raw_sym)
            if len(sym) < 6:
                continue
            buy_yi = _to_yi(_pick_first(r, ("lhb_buy", "buy_amount", "buy", "l_buy"), 0.0))
            sell_yi = _to_yi(_pick_first(r, ("lhb_sell", "sell_amount", "sell", "l_sell"), 0.0))
            net_raw = _pick_first(r, ("net_buy_amount", "net_amount", "net_buy", "lhb_net"), None)
            net_yi = _to_yi(net_raw) if net_raw is not None else round(buy_yi - sell_yi, 3)
            summary_rows.append(
                {
                    "symbol": sym,
                    "name": str(_pick_first(r, ("name", "stock_name"), sym.split(".")[0]))[:32],
                    "reason": str(_pick_first(r, ("reason", "on_reason", "list_reason"), "龙虎榜上榜"))[:256],
                    "close": round(safe_float(_pick_first(r, ("close", "price"), 0.0), 0.0), 2),
                    "pct_chg": round(safe_float(_pick_first(r, ("pct_chg", "chg_pct", "change_pct"), 0.0), 0.0), 2),
                    "buy_yi": buy_yi,
                    "sell_yi": sell_yi,
                    "net_yi": net_yi,
                }
            )

        per_sym_side_idx: dict[tuple[str, str], int] = {}
        for r in seat_raw:
            raw_sym = str(_pick_first(r, ("symbol", "ts_code", "code"), ""))
            sym = normalize_symbol(raw_sym)
            if len(sym) < 6:
                continue
            raw_side = str(_pick_first(r, ("side", "direction", "type", "bs_flag"), "BUY")).upper()
            side = "SELL" if raw_side in ("SELL", "S", "2", "卖出", "卖") else "BUY"
            sname = str(_pick_first(r, ("seat_name", "dept_name", "exalter", "org_name"), "未知营业部"))[:128]
            api_tag = str(_pick_first(r, ("hot_money", "hot_money_name", "tag"), "")) or hot_money_map.get(sname, "")
            cat, display_tag = classify_lhb_seat(sname, api_tag)
            buy_yi = _to_yi(_pick_first(r, ("buy_amount", "buy", "buy_amt"), 0.0))
            sell_yi = _to_yi(_pick_first(r, ("sell_amount", "sell", "sell_amt"), 0.0))
            net_raw = _pick_first(r, ("net_amount", "net_buy", "net_amt"), None)
            net_yi = _to_yi(net_raw) if net_raw is not None else round(buy_yi - sell_yi, 3)

            idx_key = (sym, side)
            next_idx = per_sym_side_idx.get(idx_key, 0) + 1
            if next_idx > 5:
                continue
            per_sym_side_idx[idx_key] = next_idx
            seat_rows.append(
                {
                    "symbol": sym,
                    "side": side,
                    "seat_idx": next_idx,
                    "seat_name": sname,
                    "hot_money_tag": display_tag[:64],
                    "seat_category": cat,
                    "buy_yi": buy_yi,
                    "sell_yi": sell_yi,
                    "net_yi": net_yi,
                }
            )

        return summary_rows, seat_rows

    def fetch_theme_reasons_and_news(self, trade_date_iso: str) -> list[dict[str, Any]]:
        if not self.settings.has_meoz_api_key():
            return []
        td_compact = trade_date_iso.replace("-", "")
        ad = get_meoz_adapter(self.settings)
        items: list[dict[str, Any]] = []
        try:
            try:
                reasons = ad.query("theme_reason", params={"tradedate": td_compact}, task_id=f"intel-reason-{td_compact}")
                for r in reasons[:120]:
                    raw_sym = str(_pick_first(r, ("symbol", "ts_code", "code"), ""))
                    sym = normalize_symbol(raw_sym) if raw_sym else ""
                    name = str(_pick_first(r, ("name", "stock_name"), ""))
                    theme = str(_pick_first(r, ("theme_name", "plate_name", "concept", "theme"), ""))
                    reason_txt = str(_pick_first(r, ("reason", "limit_reason", "theme_reason", "desc", "content"), "")).strip()
                    if not reason_txt:
                        continue
                    title = f"{name or theme}：{reason_txt[:80]}" if (name or theme) else reason_txt[:90]
                    nid = f"tr-{hashlib.sha1(f'{trade_date_iso}:{sym}:{title}'.encode()).hexdigest()[:16]}"
                    items.append(
                        {
                            "news_id": nid,
                            "pub_time": str(_pick_first(r, ("time", "pub_time", "first_time"), "15:00"))[:16],
                            "source": "涨停逻辑",
                            "title": title[:256],
                            "summary": reason_txt[:1000],
                            "symbols": [sym] if len(sym) >= 6 else [],
                            "themes": [t.strip() for t in re.split(r"[+、,/；;]", theme) if t.strip()][:6],
                            "sentiment_tag": "主线催化",
                        }
                    )
            except MeoZError:
                pass

            try:
                news_rows = ad.query("news", params={"tradedate": td_compact}, task_id=f"intel-news-{td_compact}")
            except MeoZError:
                try:
                    news_rows = ad.query("news", params={}, task_id=f"intel-news-latest-{td_compact}")
                except MeoZError:
                    news_rows = []

            for r in news_rows[:80]:
                title = str(_pick_first(r, ("title", "headline", "brief"), "")).strip()
                content = str(_pick_first(r, ("content", "summary", "text", "body"), title)).strip()
                if not title and not content:
                    continue
                if not title:
                    title = content[:90]
                pub_t = str(_pick_first(r, ("pub_time", "datetime", "time", "ctime"), ""))[:20]
                raw_syms = _pick_first(r, ("symbols", "codes", "stocks"), [])
                syms: list[str] = []
                if isinstance(raw_syms, list):
                    syms = [normalize_symbol(str(s)) for s in raw_syms if str(s).strip()]
                elif isinstance(raw_syms, str) and raw_syms.strip():
                    syms = [normalize_symbol(s) for s in re.split(r"[,;\s]+", raw_syms) if _extract_6digit_code(s)]
                raw_themes = _pick_first(r, ("themes", "plates", "concepts", "tags"), [])
                themes = (
                    [str(t).strip() for t in raw_themes if str(t).strip()][:6]
                    if isinstance(raw_themes, list)
                    else [t.strip() for t in re.split(r"[,;、/]+", str(raw_themes)) if t.strip()][:6]
                )
                sent = "利好催化" if any(k in title for k in ("大增", "突破", "中标", "涨停", "利好", "签单", "暴涨", "政策", "国产")) else (
                    "风险提示" if any(k in title for k in ("减持", "立案", "问询", "异动", "停牌", "业绩预亏", "跌停")) else "盘中快讯"
                )
                nid = f"nw-{hashlib.sha1(f'{trade_date_iso}:{pub_t}:{title}'.encode()).hexdigest()[:16]}"
                items.append(
                    {
                        "news_id": nid,
                        "pub_time": pub_t[-8:] if len(pub_t) >= 8 else (pub_t or "实时"),
                        "source": str(_pick_first(r, ("src", "source", "channel"), "盘中电报"))[:32],
                        "title": title[:256],
                        "summary": content[:1000],
                        "symbols": syms,
                        "themes": themes,
                        "sentiment_tag": sent,
                    }
                )
        finally:
            ad.close()
        return items

    def fetch_anomaly_forecasts(self, trade_date_iso: str) -> list[dict[str, Any]]:
        if not self.settings.has_meoz_api_key():
            return []
        td_compact = trade_date_iso.replace("-", "")
        ad = get_meoz_adapter(self.settings)
        try:
            rows = ad.query("anomaly_forecast", params={"tradedate": td_compact}, task_id=f"intel-anom-{td_compact}")
        except MeoZError:
            try:
                rows = ad.query("anomaly_forecast", params={}, task_id=f"intel-anom-latest-{td_compact}")
            except MeoZError:
                return []
        finally:
            ad.close()

        out: list[dict[str, Any]] = []
        for r in rows[:100]:
            raw_sym = str(_pick_first(r, ("symbol", "ts_code", "code"), ""))
            sym = normalize_symbol(raw_sym)
            if len(sym) < 6:
                continue
            name = str(_pick_first(r, ("name", "stock_name"), sym.split(".")[0]))[:32]
            dev10 = round(safe_float(_pick_first(r, ("dev_10d", "dev_10d_pct", "deviation_10d", "pct_10d"), 0.0), 0.0), 1)
            dev30 = round(safe_float(_pick_first(r, ("dev_30d", "dev_30d_pct", "deviation_30d", "pct_30d"), 0.0), 1), 1)
            room = safe_float(_pick_first(r, ("room_pct", "trigger_pct", "left_pct", "next_trigger_pct"), None), -1.0)
            if room < 0:
                room = round(max(0.0, min(100.0 - dev10, 200.0 - dev30)), 1)
            else:
                room = round(room, 1)
            risk = "DANGER" if (room <= 12.0 or dev10 >= 88.0 or dev30 >= 180.0) else (
                "WATCH" if (room <= 25.0 or dev10 >= 70.0 or dev30 >= 145.0) else "SAFE"
            )
            atype = str(_pick_first(r, ("anomaly_type", "type", "rule_type"), "严重异动监控"))[:64]
            note = str(_pick_first(r, ("note", "desc", "forecast_note"), ""))[:256]
            if not note:
                note = f"10日偏离 {dev10:.1f}% / 30日偏离 {dev30:.1f}%，距监管红线剩余空间约 {room:.1f}%"
            out.append(
                {
                    "symbol": sym,
                    "name": name,
                    "anomaly_type": atype,
                    "dev_10d_pct": dev10,
                    "dev_30d_pct": dev30,
                    "room_to_trigger_pct": room,
                    "risk_level": risk,
                    "forecast_note": note,
                }
            )
        return out


class _PublicCommunityCircuitBreaker:
    """Short-timeout, cooldown-protected base for public read-only community endpoints."""

    def __init__(self, cooldown_seconds: float = 180.0) -> None:
        self._cooldown_until: float = 0.0
        self._cooldown_seconds = cooldown_seconds

    def is_open(self) -> bool:
        return time.time() < self._cooldown_until

    def trip(self) -> None:
        self._cooldown_until = time.time() + self._cooldown_seconds


class TaogubaPublicAdapter(_PublicCommunityCircuitBreaker):
    """Lightweight read-only adapter for Taoguba public hot-stock popularity ranking.

    Strictly accesses public ranking JSON with 4.5s timeout and 180s error cooldown.
    Never uses auth cookies, never solves/bypasses CAPTCHAs, returns [] on any failure.
    """

    PUBLIC_HOT_URL = "https://www.tgb.cn/new/nrnt/getNoticeStock?type=H"

    def fetch_hot_ranks(self) -> list[dict[str, Any]]:
        if self.is_open():
            return []
        headers = {
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/126.0.0.0 Safari/537.36",
            "Accept": "application/json, text/plain, */*",
            "Referer": "https://www.tgb.cn/",
        }
        try:
            with httpx.Client(timeout=4.5, verify=certifi.where(), follow_redirects=False) as client:
                resp = client.get(self.PUBLIC_HOT_URL, headers=headers)
                if resp.status_code != 200:
                    self.trip()
                    return []
                payload = resp.json()
        except Exception as exc:
            logger.debug("Taoguba public hot fetch degraded gracefully: %s", type(exc).__name__)
            self.trip()
            return []

        raw_list = payload.get("dto") if isinstance(payload, dict) else None
        if not isinstance(raw_list, list):
            return []

        dedup: dict[str, dict[str, Any]] = {}
        for idx, item in enumerate(raw_list[:40]):
            if not isinstance(item, dict):
                continue
            code = _extract_6digit_code(str(item.get("fullCode") or item.get("stockCode") or item.get("code") or ""))
            if not code:
                continue
            sym = normalize_symbol(code)
            name = str(item.get("stockName") or item.get("name") or code)[:32]
            raw_rank = max(1, int(safe_float(item.get("ranking") or item.get("rank") or (idx + 1), idx + 1)))
            rank_chg = int(safe_float(item.get("rankingChange") or item.get("change") or 0, 0))
            heat = round(safe_float(item.get("hotValue") or item.get("popularity") or max(10, 100 - idx * 2), 0.0), 1)
            gn = str(item.get("gn") or item.get("concept") or item.get("reason") or "")[:64]
            if sym not in dedup or raw_rank < dedup[sym]["_raw_rank"]:
                dedup[sym] = {
                    "source": "taoguba",
                    "source_label": "淘股吧人气",
                    "symbol": sym,
                    "code": code,
                    "name": name,
                    "_raw_rank": raw_rank,
                    "rank_change": rank_chg,
                    "heat_score": heat,
                    "heat_tag": gn,
                }
        ordered = sorted(dedup.values(), key=lambda x: (x["_raw_rank"], -x["heat_score"]))[:30]
        return [
            {
                "source": x["source"],
                "source_label": x["source_label"],
                "symbol": x["symbol"],
                "code": x["code"],
                "name": x["name"],
                "rank_num": rank_idx,
                "rank_change": x["rank_change"],
                "heat_score": x["heat_score"],
                "heat_tag": x["heat_tag"],
            }
            for rank_idx, x in enumerate(ordered, start=1)
        ]


class FupanlaPublicAdapter(_PublicCommunityCircuitBreaker):
    """Lightweight read-only adapter for public Fupanla-style board/popularity summary.

    Gracefully returns [] on any network/rate-limit/schema drift without impacting the workstation.
    """

    PUBLIC_BOARD_URL = "https://www.fupanla.com/api/public/hot-stocks"

    def fetch_hot_ranks(self) -> list[dict[str, Any]]:
        if self.is_open():
            return []
        headers = {
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/126.0.0.0 Safari/537.36",
            "Accept": "application/json",
        }
        try:
            with httpx.Client(timeout=4.0, verify=certifi.where(), follow_redirects=False) as client:
                resp = client.get(self.PUBLIC_BOARD_URL, headers=headers)
                if resp.status_code != 200:
                    self.trip()
                    return []
                payload = resp.json()
        except Exception as exc:
            logger.debug("Fupanla public fetch degraded gracefully: %s", type(exc).__name__)
            self.trip()
            return []

        raw_list = payload.get("data") if isinstance(payload, dict) else (payload if isinstance(payload, list) else None)
        if not isinstance(raw_list, list):
            return []

        dedup: dict[str, dict[str, Any]] = {}
        for idx, item in enumerate(raw_list[:40]):
            if not isinstance(item, dict):
                continue
            code = _extract_6digit_code(str(item.get("code") or item.get("symbol") or ""))
            if not code:
                continue
            sym = normalize_symbol(code)
            name = str(item.get("name") or code)[:32]
            raw_rank = max(1, int(safe_float(item.get("rank") or (idx + 1), idx + 1)))
            rank_chg = int(safe_float(item.get("rank_change") or 0, 0))
            tag = str(item.get("reason") or item.get("theme") or "")[:64]
            if sym not in dedup or raw_rank < dedup[sym]["_raw_rank"]:
                dedup[sym] = {
                    "source": "fupanla",
                    "source_label": "复盘啦热股",
                    "symbol": sym,
                    "code": code,
                    "name": name,
                    "_raw_rank": raw_rank,
                    "rank_change": rank_chg,
                    "heat_score": round(max(10.0, 96.0 - idx * 2.0), 1),
                    "heat_tag": tag,
                }
        ordered = sorted(dedup.values(), key=lambda x: (x["_raw_rank"], -x["heat_score"]))[:30]
        return [
            {
                "source": x["source"],
                "source_label": x["source_label"],
                "symbol": x["symbol"],
                "code": x["code"],
                "name": x["name"],
                "rank_num": rank_idx,
                "rank_change": x["rank_change"],
                "heat_score": x["heat_score"],
                "heat_tag": x["heat_tag"],
            }
            for rank_idx, x in enumerate(ordered, start=1)
        ]
