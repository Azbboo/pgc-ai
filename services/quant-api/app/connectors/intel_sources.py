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
  Strictly public, short timeout (4.5s), rate-limited with 180s failure cooldown,
  never bypasses auth/paywalls/CAPTCHAs, degrades gracefully to empty list on error.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
import uuid
from typing import Any

import certifi
import httpx

from app.config import Settings, get_settings
from app.connectors.lhb_bundle import _pick_first, parse_lhb_bundle
from app.connectors.lhb_bundle import _to_yi as _to_yi
from app.connectors.lhb_bundle import classify_lhb_seat as classify_lhb_seat
from app.connectors.meoz_adapter import MeoZError, MeoZForbiddenError, get_meoz_adapter
from app.domains.market.sessions import now_cn
from app.domains.review.seat_registry import aliases_for_day, normalize_seat_pattern
from app.infra.redis_client import get_redis_runtime
from app.services.market_data_service import normalize_symbol
from app.utils.math_safe import safe_float

logger = logging.getLogger("pgc_ai.intel_sources")


def _cap_block_key(apiname: str) -> str:
    return f"pgc:meoz:cap:blocked:{apiname}"


_HOT_COOL_STEPS = (900, 1800, 3600)
_HOT_CLAIM_LUA = (
    "local s=redis.call('GET',KEYS[1]); local now=tonumber(ARGV[1]); local tok=ARGV[2]; local pttl=tonumber(ARGV[3]); "
    "if not s then return {'ok','0','0'} end; local c=cjson.decode(s); "
    "local u=tonumber(c['cooldown_until'] or 0) or 0; local st=tonumber(c['streak'] or 0) or 0; local up=tonumber(c['updated_at'] or 0) or 0; "
    "if u>now then return {'cooling',tostring(st),tostring(up)} end; "
    "if st>0 then if redis.call('SET',KEYS[2],tok,'NX','EX',pttl) then return {'probe',tostring(st),tostring(up)} end; return {'busy',tostring(st),tostring(up)} end; "
    "return {'ok','0',tostring(up)}"
)
_HOT_COMMIT_LUA = (
    "local m=ARGV[1]; local tok=ARGV[2]; local eu=tonumber(ARGV[3]) or 0; local pl=ARGV[4]; local ttl=tonumber(ARGV[5]) or 7200; local ip=ARGV[6]=='1'; "
    "if ip and redis.call('GET',KEYS[2])~=tok then return 0 end; "
    "local cur=redis.call('GET',KEYS[1]); if cur and (tonumber(cjson.decode(cur)['updated_at'] or 0) or 0)>eu then if ip then redis.call('DEL',KEYS[2]) end; return 0 end; "
    "if m=='ok' then redis.call('DEL',KEYS[1]) else redis.call('SET',KEYS[1],pl,'EX',ttl) end; "
    "if ip then redis.call('DEL',KEYS[2]) end; return 1"
)
_LOCAL_HOT_LOCK = threading.Lock()
_LOCAL_HOT_STATE: dict[str, tuple[float, str]] = {}


def reset_hotstock_local_cooldowns() -> None:
    with _LOCAL_HOT_LOCK:
        _LOCAL_HOT_STATE.clear()


def _hot_keys(kind: str, historical: bool, td_compact: str) -> tuple[str, str]:
    base = f"pgc:meoz:cool:hotstock:{'hist' if historical else 'live'}:{kind}:{td_compact if kind == 'wc&renqi' else 'all'}"
    return base, f"{base}:probe"


def _mem_claim(store: dict[str, tuple[float, str]], lock: Any, sk: str, pk: str, now: float, tok: str, pttl: int) -> tuple[str, int, float]:
    with lock:
        ent = store.get(sk)
        st = json.loads(ent[1]) if ent and ent[0] > now else None
        if not st:
            store.pop(sk, None)
            return "ok", 0, 0.0
        if float(st.get("cooldown_until", 0)) > now:
            return "cooling", int(st.get("streak", 0)), float(st.get("updated_at", 0))
        if int(st.get("streak", 0)) > 0:
            pe = store.get(pk)
            if pe and pe[0] > now:
                return "busy", int(st["streak"]), float(st["updated_at"])
            store[pk] = (now + pttl, tok)
            return "probe", int(st["streak"]), float(st["updated_at"])
        return "ok", 0, float(st.get("updated_at", 0))


def _mem_commit(
    store: dict[str, tuple[float, str]], lock: Any, sk: str, pk: str, *,
    ok: bool, tok: str, exp_upd: float, is_probe: bool, raw: str, exp_at: float, cap: int = 0,
) -> None:
    with lock:
        now = time.time()
        if is_probe:
            pe = store.get(pk)
            if not pe or pe[1] != tok or pe[0] <= now:
                return
            store.pop(pk, None)
        ce = store.get(sk)
        if ce and ce[0] > now and float(json.loads(ce[1]).get("updated_at", 0)) > exp_upd:
            return
        if ok:
            store.pop(sk, None)
        else:
            if cap and len(store) >= cap and sk not in store:
                store.pop(min(store, key=lambda k: store[k][0]), None)
            store[sk] = (exp_at, raw)


def _claim_hotstock(rt: Any, sk: str, pk: str, now: float, tok: str, pttl: int = 30) -> tuple[str, int, float, bool]:
    if rt.is_redis_enabled or rt.redis_url:
        try:
            res = rt.eval_shared(_HOT_CLAIM_LUA, (sk, pk), (f"{now:.6f}", tok, str(pttl)))
            return str(res[0]), int(res[1]), float(res[2]), True
        except Exception:
            return (*_mem_claim(_LOCAL_HOT_STATE, _LOCAL_HOT_LOCK, sk, pk, now, tok, pttl), False)
    return (*_mem_claim(rt._mem_cache, rt._mem_lock, sk, pk, now, tok, pttl), True)


def _commit_hotstock(
    rt: Any, sk: str, pk: str, *, ok: bool, tok: str, exp_upd: float, is_probe: bool,
    shared: bool, next_streak: int = 0, cooldown_s: int = 0, now: float = 0.0,
) -> None:
    ttl = max(7200, cooldown_s * 2)
    raw = "" if ok else json.dumps({"streak": next_streak, "cooldown_until": now + cooldown_s, "updated_at": now}, ensure_ascii=False)
    if not shared:
        _mem_commit(_LOCAL_HOT_STATE, _LOCAL_HOT_LOCK, sk, pk, ok=ok, tok=tok, exp_upd=exp_upd, is_probe=is_probe, raw=raw, exp_at=now + ttl, cap=128)
        return
    if rt.is_redis_enabled or rt.redis_url:
        try:
            rt.eval_shared(_HOT_COMMIT_LUA, (sk, pk), ("ok" if ok else "fail", tok, f"{exp_upd:.6f}", raw, str(ttl), "1" if is_probe else "0"))
        except Exception:
            _mem_commit(_LOCAL_HOT_STATE, _LOCAL_HOT_LOCK, sk, pk, ok=ok, tok=tok, exp_upd=exp_upd, is_probe=is_probe, raw=raw, exp_at=now + ttl, cap=128)
        return
    _mem_commit(rt._mem_cache, rt._mem_lock, sk, pk, ok=ok, tok=tok, exp_upd=exp_upd, is_probe=is_probe, raw=raw, exp_at=now + ttl)


def _extract_6digit_code(raw: str) -> str:
    m = re.search(r"\b([036]\d{5}|[489]\d{5})\b", str(raw or ""))
    return m.group(1) if m else ""


class MeoZIntelFetcher:
    """Fetches structured intelligence from official MeoZ endpoints with strict channel isolation."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def fetch_hot_stocks(self, trade_date: str, *, historical: bool = False) -> list[dict[str, Any]]:
        if not self.settings.has_meoz_api_key():
            return []
        td_compact = trade_date.replace("-", "")
        rt, blocked = get_redis_runtime(self.settings), _cap_block_key("hotstock")
        if rt.get_json(blocked):
            return []
        ad, rows, mode_lbl = get_meoz_adapter(self.settings), [], "hist" if historical else "live"

        def _record_fail(sk: str, pk: str, kind: str, tok: str, prev_st: int, prev_u: float, is_p: bool, sh: bool, err_kind: str, biz: Any = None, sc: Any = None) -> None:
            streak = prev_st + 1
            cd = _HOT_COOL_STEPS[min(streak - 1, len(_HOT_COOL_STEPS) - 1)]
            _commit_hotstock(rt, sk, pk, ok=False, tok=tok, exp_upd=prev_u, is_probe=is_p, shared=sh, next_streak=streak, cooldown_s=cd, now=time.time())
            (logger.warning if streak == 1 else logger.debug)(
                "hotstock %s (%s) failed kind=%s biz=%s status=%s streak=%d cooldown=%ds",
                kind, mode_lbl, err_kind, biz, sc, streak, cd,
            )

        try:
            for kind in (("wc&renqi",) if historical else ("wc&renqi", "dfcf&guba", "xq&resou")):
                sk, pk = _hot_keys(kind, historical, td_compact)
                tok, now = uuid.uuid4().hex, time.time()
                claim, prev_st, prev_u, sh = _claim_hotstock(rt, sk, pk, now, tok)
                if claim in ("cooling", "busy"):
                    continue
                is_p = claim == "probe"
                params = {"type": kind, **({"tradedate": td_compact} if kind == "wc&renqi" else {})}
                try:
                    page = ad.query("hotstock", params=params, task_id=f"intel-hot-{td_compact}")
                except MeoZForbiddenError:
                    rt.set_json(blocked, {"blocked": True}, ttl_seconds=6 * 3600)
                    logger.warning("hotstock returned 403, pausing refresh for six hours")
                    break
                except MeoZError as exc:
                    _record_fail(sk, pk, kind, tok, prev_st, prev_u, is_p, sh, exc.error_kind or f"http_{exc.status_code}", exc.biz_code, exc.status_code)
                    continue
                valid_page = [
                    {**item, "_position": n}
                    for n, item in enumerate(page, 1)
                    if isinstance(item, dict)
                    and len(sym := normalize_symbol(str(_pick_first(item, ("s", "symbol", "ts_code", "code", "stock_code"), "")))) >= 6
                    and _extract_6digit_code(sym.split(".")[0])
                ]
                if page and not valid_page:
                    _record_fail(sk, pk, kind, tok, prev_st, prev_u, is_p, sh, "all_filtered", None, 200)
                    continue
                if prev_st > 0 or is_p:
                    _commit_hotstock(rt, sk, pk, ok=True, tok=tok, exp_upd=prev_u, is_probe=is_p, shared=sh)
                    if prev_st > 0:
                        logger.info("hotstock %s (%s) recovered after %d failures", kind, mode_lbl, prev_st)
                rows.extend(valid_page)
        finally:
            ad.close()

        dedup: dict[str, dict[str, Any]] = {}
        for r in rows:
            sym = normalize_symbol(str(_pick_first(r, ("s", "symbol", "ts_code", "code", "stock_code"), "")))
            if len(sym) < 6 or not _extract_6digit_code(sym.split(".")[0]):
                continue
            code = sym.split(".")[0]
            name = str(_pick_first(r, ("n", "name", "stock_name", "sec_name"), code))[:32]
            raw_rank = max(1, int(safe_float(_pick_first(r, ("rank", "hot_rank", "rank_num", "order"), r["_position"]), r["_position"])))
            rank_chg = int(safe_float(_pick_first(r, ("rank_change", "change", "rank_chg", "chg_rank"), 0), 0))
            heat_score = round(safe_float(_pick_first(r, ("value", "heat_score", "hot_value", "heat", "score", "popularity"), 0), 0.0), 1)
            tag = str(_pick_first(r, ("tag", "concept", "reason", "hot_tag", "source"), ""))[:64]
            prev = dedup.get(sym)
            if prev:
                if name == code:
                    name = prev["name"]
                elif prev["name"] == code:
                    prev["name"] = name
            if prev is None or (raw_rank, -heat_score) < (prev["_raw_rank"], -prev["heat_score"]):
                dedup[sym] = {
                    "source": "meoz_hot", "source_label": "全网人气榜", "symbol": sym, "code": code,
                    "name": name, "_raw_rank": raw_rank, "rank_change": rank_chg, "heat_score": heat_score, "heat_tag": tag,
                }
        ordered = sorted(dedup.values(), key=lambda x: (x["_raw_rank"], -x["heat_score"]))[:60]
        return [
            {k: item[k] for k in ("source", "source_label", "symbol", "code", "name", "rank_change", "heat_score", "heat_tag")}
            | {"rank_num": rank_idx}
            for rank_idx, item in enumerate(ordered, start=1)
        ]

    def fetch_lhb_bundle(
        self,
        trade_date_iso: str,
        *,
        alias_rows: list[dict[str, Any]] | None = None,
        hm_entries: list[tuple[str, str, str]] | None = None,
        stock_ctx_map: dict[str, dict[str, Any]] | None = None,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Fetch daily LHB summary + brokerage seats + hot-money tags on isolated history endpoint."""
        if not self.settings.has_meoz_api_key():
            return [], []
        td_compact = trade_date_iso.replace("-", "")
        ad = get_meoz_adapter(self.settings)
        hot_money_map: dict[str, str] = {}
        current = td_compact == now_cn().strftime("%Y%m%d")
        if alias_rows is not None:
            alias_rows = aliases_for_day(alias_rows, trade_date_iso)
        local_hm_entries: list[tuple[str, str, str]] = list(hm_entries or []) if current else []
        try:
            if current and not local_hm_entries:
                try:
                    hm_raw = ad.query(
                        "longhubang_hot_money",
                        params={},
                        task_id=f"intel-lhb-hm-{td_compact}",
                        force_history=True,
                    )
                    for h in hm_raw:
                        tname = str(_pick_first(h, ("name", "hot_money", "hot_money_name", "tag", "alias"), "")).strip()
                        tdesc = str(h.get("description") or "").strip()
                        seats_field = h.get("seats")
                        if isinstance(seats_field, list) and tname:
                            for raw_s in seats_field:
                                s_str = str(raw_s or "").strip()
                                if s_str:
                                    hot_money_map[s_str] = tname
                                    norm_s = normalize_seat_pattern(s_str)
                                    if norm_s:
                                        local_hm_entries.append((norm_s, tname, tdesc))
                        else:
                            sname = str(_pick_first(h, ("seat_name", "dept_name", "exalter", "org_name"), "")).strip()
                            if sname and tname:
                                hot_money_map[sname] = tname
                                norm_s = normalize_seat_pattern(sname)
                                if norm_s:
                                    local_hm_entries.append((norm_s, tname, tdesc))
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

        return parse_lhb_bundle(
            trade_date_iso, stock_raw, seat_raw, hot_money_map, alias_rows, local_hm_entries, stock_ctx_map,
        )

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
                    items.append({
                        "news_id": nid, "pub_time": str(_pick_first(r, ("time", "pub_time", "first_time"), "15:00"))[:16],
                        "source": "涨停逻辑", "title": title[:256], "summary": reason_txt[:1000],
                        "symbols": [sym] if len(sym) >= 6 else [],
                        "themes": [t.strip() for t in re.split(r"[+、,/；;]", theme) if t.strip()][:6],
                        "sentiment_tag": "主线催化",
                    })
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
                items.append({
                    "news_id": nid, "pub_time": pub_t[-8:] if len(pub_t) >= 8 else (pub_t or "实时"),
                    "source": str(_pick_first(r, ("src", "source", "channel"), "盘中电报"))[:32],
                    "title": title[:256], "summary": content[:1000], "symbols": syms, "themes": themes, "sentiment_tag": sent,
                })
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
            out.append({
                "symbol": sym, "name": name, "anomaly_type": atype, "dev_10d_pct": dev10,
                "dev_30d_pct": dev30, "room_to_trigger_pct": room, "risk_level": risk, "forecast_note": note,
            })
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
    """Lightweight read-only adapter for Taoguba public hot-stock popularity ranking."""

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
                    "source": "taoguba", "source_label": "淘股吧人气", "symbol": sym, "code": code,
                    "name": name, "_raw_rank": raw_rank, "rank_change": rank_chg, "heat_score": heat, "heat_tag": gn,
                }
        ordered = sorted(dedup.values(), key=lambda x: (x["_raw_rank"], -x["heat_score"]))[:30]
        return [
            {k: x[k] for k in ("source", "source_label", "symbol", "code", "name", "rank_change", "heat_score", "heat_tag")}
            | {"rank_num": rank_idx}
            for rank_idx, x in enumerate(ordered, start=1)
        ]
