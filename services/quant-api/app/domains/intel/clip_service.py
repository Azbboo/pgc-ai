"""Forum clip cross-check persistence, hindsight return tracking & author scorecard."""

from __future__ import annotations

import inspect
import time
import uuid
from datetime import UTC, date, datetime
from typing import Any

from app.config import Settings
from app.domains.audit.logger import write_audit_log
from app.domains.copilot.metering import finalize_ai_usage
from app.domains.intel.baseline_seed import _latest_db_trade_date, ensure_intel_baseline_if_empty
from app.domains.intel.clip_parser import (
    MAX_IMAGE_BASE64_LEN,
    _call_multimodal_llm,
    _compute_hindsight_returns,
    _extract_mentions_from_text_offline,
    _lookup_stock_price_on_or_near,
    _resolve_mention_symbol,
)
from app.domains.intel.dossier_service import get_stock_intel_dossier
from app.engines.driver_attribution import attribute_stock_drivers
from app.engines.intel_crosscheck import evaluate_clip_mention
from app.services.llm_config_service import _resolve_llm_effective
from app.storage.duckdb_client import DuckDBClient
from app.utils.math_safe import safe_div, safe_float


async def parse_and_save_clip(
    db: DuckDBClient,
    *,
    user_id: str,
    source_platform: str = "淘股吧",
    author_name: str = "未署名博主",
    title: str = "",
    raw_text: str = "",
    image_base64: str | None = None,
    trade_date: str | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Parse pasted forum/blogger text or screenshot, cross-check against real market data, and save."""
    ensure_intel_baseline_if_empty(db)
    clean_text = str(raw_text or "").strip()
    clean_img = str(image_base64 or "").strip() or None

    if not clean_text and not clean_img:
        raise ValueError("请先粘贴复盘文字内容，或直接 Ctrl+V 粘贴复盘截图。")
    if clean_img and len(clean_img) > MAX_IMAGE_BASE64_LEN:
        raise ValueError("截图体积过大（请控制在 4MB 以内后重试）。")

    td_iso = trade_date or _latest_db_trade_date(db, settings)
    try:
        td_obj = date.fromisoformat(td_iso)
    except ValueError:
        td_iso = _latest_db_trade_date(db, settings)
        td_obj = date.fromisoformat(td_iso)

    t0 = time.perf_counter()
    sig_params = inspect.signature(_call_multimodal_llm).parameters
    llm_kwargs: dict[str, Any] = {}
    if "db" in sig_params:
        llm_kwargs["db"] = db
    u_out: dict[str, int] = {}
    if "usage_out" in sig_params:
        llm_kwargs["usage_out"] = u_out
    llm_parsed, vision_note = await _call_multimodal_llm(clean_text, clean_img, settings, **llm_kwargs)

    mentions_map: dict[str, dict[str, Any]] = {}
    llm_used = bool(llm_parsed)
    parse_engine = "视觉大模型" if (llm_used and clean_img) else ("大模型拆解" if llm_used else "本地量化词典引擎")
    model_name = _resolve_llm_effective(settings, db=db)[1] if llm_used else ""
    finalize_ai_usage(
        db,
        agent_role="clip_parser",
        user_id=user_id or None,
        llm_used=llm_used,
        model_name=model_name,
        engine_mode=parse_engine,
        prompt_tokens=u_out.get("prompt_tokens", 0),
        completion_tokens=u_out.get("completion_tokens", 0),
        status_str="OK",
        latency_ms=int((time.perf_counter() - t0) * 1000),
        settings=settings,
    )

    if llm_parsed:
        for item in llm_parsed.get("mentions") or []:
            if not isinstance(item, dict):
                continue
            resolved = _resolve_mention_symbol(db, str(item.get("name") or ""), str(item.get("code") or ""))
            if not resolved:
                continue
            sym, name = resolved
            stance = str(item.get("stance") or "BULL").upper()
            if stance not in ("BULL", "BEAR", "PULLBACK", "WATCH"):
                stance = "WATCH"
            mentions_map[sym] = {
                "symbol": sym,
                "name": name,
                "stance": stance,
                "logic": str(item.get("logic") or "")[:300],
            }

    # Always supplement with deterministic local A-share dictionary extraction on text
    for item in _extract_mentions_from_text_offline(db, clean_text):
        if item["symbol"] not in mentions_map:
            mentions_map[item["symbol"]] = item

    # Cross-verify each extracted stock against live quote, LHB, crowding & anomaly redline
    verified_mentions: list[dict[str, Any]] = []
    crowded_names: list[str] = []
    resonance_names: list[str] = []

    for sym, m in list(mentions_map.items())[:16]:
        dossier = get_stock_intel_dossier(db, sym, user_id=user_id)
        price = safe_float(dossier.get("price"), 0.0) or _lookup_stock_price_on_or_near(db, sym, td_iso)
        pct = safe_float(dossier.get("pct_chg"), 0.0)
        boards = int(dossier.get("boards") or 0)
        lhb_latest = dossier.get("lhb", {}).get("latest") or {}
        lhb_profile = str(lhb_latest.get("seat_profile") or "")
        anom_risk = str((dossier.get("anomaly") or {}).get("risk_level") or "SAFE")
        drv = attribute_stock_drivers(symbol=sym, name=m["name"], consec_boards=boards)

        # Reconstruct crowding verdict object cleanly
        from app.engines.intel_crosscheck import CrowdingVerdict

        c_dict = dossier["crowding"]
        c_obj = CrowdingVerdict(
            signal_code=c_dict["signal_code"],
            signal_label=c_dict["signal_label"],
            crowd_score=int(c_dict["crowd_score"]),
            tone=c_dict["tone"],
            verdict_text=c_dict["verdict_text"],
        )
        cross_grade, cross_reason = evaluate_clip_mention(
            stance=m["stance"],
            pct_chg=pct,
            boards=boards,
            vol_mult=1.5,
            crowding=c_obj,
            lhb_profile=lhb_profile,
            anomaly_risk=anom_risk,
            meta_pct=drv.meta_pct,
        )
        if cross_grade in ("一致防坑", "高位回避"):
            crowded_names.append(m["name"])
        elif cross_grade == "共振关注":
            resonance_names.append(m["name"])

        verified_mentions.append(
            {
                "mention_id": f"cm-{uuid.uuid4().hex[:10]}",
                "symbol": sym,
                "code": sym.split(".")[0],
                "name": m["name"],
                "stance": m["stance"],
                "logic_note": m["logic"] or f"原帖提及（{m['stance']}）",
                "mention_price": round(price, 2),
                "pct_chg": round(pct, 2),
                "boards": boards,
                "lhb_profile": lhb_profile,
                "crowding_label": c_obj.signal_label,
                "cross_grade": cross_grade,
                "cross_reason": cross_reason,
            }
        )

    clip_id = f"clip-{uuid.uuid4().hex[:10]}"
    eff_author = str(author_name or "未署名博主").strip()[:64] or "未署名博主"
    eff_platform = str(source_platform or "淘股吧").strip()[:32] or "淘股吧"
    eff_title = (
        str(title or "").strip()
        or str((llm_parsed or {}).get("title") or "").strip()
        or (clean_text.splitlines()[0][:48] if clean_text else f"{eff_platform}截图复盘拆解")
    )[:160]

    overall_stance = str((llm_parsed or {}).get("overall_stance") or "").strip()
    if not overall_stance:
        bull_n = sum(1 for x in verified_mentions if x["stance"] in ("BULL", "PULLBACK"))
        bear_n = sum(1 for x in verified_mentions if x["stance"] == "BEAR")
        if bear_n > bull_n:
            overall_stance = "谨慎防守"
        elif bull_n > 0:
            overall_stance = "看多进攻"
        else:
            overall_stance = "中性观察"

    ai_summary = str((llm_parsed or {}).get("summary") or "").strip()
    if not ai_summary:
        if verified_mentions:
            names_str = "、".join(x["name"] for x in verified_mentions[:6])
            ai_summary = (
                f"共拆解出 {len(verified_mentions)} 只提及标的（{names_str}），整体倾向「{overall_stance}」。"
                + (f"其中 { '、'.join(resonance_names[:3]) } 与盘面/游资形成良性共振；" if resonance_names else "")
                + (f"注意 { '、'.join(crowded_names[:3]) } 存在一致拥挤或高位风控信号，切忌盲目追高。" if crowded_names else "建议结合分歧低吸买点择优跟踪。")
            )
        else:
            ai_summary = vision_note or "已归档该条复盘笔记，正文未直接匹配到具体 A 股代码或简称。"

    crowding_warning = (
        f"防坑预警：原帖看多的 {'、'.join(crowded_names[:4])} 已处于全网高拥挤/拉萨接盘或监管红线区，次日防兑现核按钮！"
        if crowded_names
        else ""
    )

    now = datetime.now(UTC).replace(tzinfo=None)
    eff_uid = user_id.strip()
    if not eff_uid:
        raise ValueError("缺少有效用户身份，无法保存复盘笔记")

    db.execute(
        """
        INSERT INTO intel_clips
        (clip_id, user_id, trade_date, source_platform, author_name, title, raw_text, has_image, ai_summary, overall_stance, crowding_warning, parse_engine, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            clip_id,
            eff_uid,
            td_obj,
            eff_platform,
            eff_author,
            eff_title,
            clean_text[:8000],
            bool(clean_img),
            ai_summary[:2000],
            overall_stance[:24],
            crowding_warning[:256],
            parse_engine[:32],
            now,
        ],
    )

    if verified_mentions:
        db.executemany(
            """
            INSERT INTO intel_clip_mentions
            (mention_id, clip_id, user_id, trade_date, symbol, name, stance, logic_note, mention_price, cross_grade, cross_reason, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    vm["mention_id"],
                    clip_id,
                    eff_uid,
                    td_obj,
                    vm["symbol"],
                    vm["name"],
                    vm["stance"],
                    vm["logic_note"][:512],
                    vm["mention_price"],
                    vm["cross_grade"],
                    vm["cross_reason"][:512],
                    now,
                )
                for vm in verified_mentions
            ],
        )

    write_audit_log(
        db,
        category="user_action",
        action="clip_create",
        actor_user_id=user_id,
        resource_type="intel_clip",
        resource_id=clip_id,
        detail={"source_platform": eff_platform, "author_name": eff_author, "mentions_count": len(verified_mentions)},
    )
    return {
        "clip_id": clip_id,
        "trade_date": td_iso,
        "source_platform": eff_platform,
        "author_name": eff_author,
        "title": eff_title,
        "has_image": bool(clean_img),
        "ai_summary": ai_summary,
        "overall_stance": overall_stance,
        "crowding_warning": crowding_warning,
        "parse_engine": parse_engine,
        "vision_note": vision_note,
        "mentions": verified_mentions,
        "created_at": now.isoformat(),
    }


def list_clips(
    db: DuckDBClient,
    user_id: str,
    trade_date: str | None = None,
    author: str | None = None,
    limit: int = 25,
) -> list[dict[str, Any]]:
    eff_uid = user_id.strip()
    if not eff_uid:
        return []
    clauses = ["user_id = ?"]
    params: list[Any] = [eff_uid]
    if trade_date:
        clauses.append("trade_date = ?")
        params.append(trade_date)
    if author:
        clauses.append("author_name = ?")
        params.append(author)
    params.append(limit)

    clips = db.fetchall_dicts(
        f"""
        SELECT clip_id, trade_date, source_platform, author_name, title, raw_text, has_image,
               ai_summary, overall_stance, crowding_warning, parse_engine, created_at
        FROM intel_clips
        WHERE {' AND '.join(clauses)}
        ORDER BY created_at DESC
        LIMIT ?
        """,
        params,
    )
    if not clips:
        return []

    clip_ids = [str(c["clip_id"]) for c in clips]
    placeholders = ",".join(["?"] * len(clip_ids))
    m_rows = db.fetchall_dicts(
        f"""
        SELECT mention_id, clip_id, trade_date, symbol, name, stance, logic_note,
               mention_price, cross_grade, cross_reason
        FROM intel_clip_mentions
        WHERE clip_id IN ({placeholders})
        ORDER BY created_at ASC
        """,
        clip_ids,
    )

    by_clip: dict[str, list[dict[str, Any]]] = {}
    for m in m_rows:
        td_s = str(m["trade_date"])[:10]
        hindsight = _compute_hindsight_returns(db, str(m["symbol"]), td_s, safe_float(m.get("mention_price"), 0.0))
        by_clip.setdefault(str(m["clip_id"]), []).append(
            {
                "mention_id": str(m["mention_id"]),
                "symbol": str(m["symbol"]),
                "code": str(m["symbol"]).split(".")[0],
                "name": str(m["name"]),
                "stance": str(m["stance"]),
                "logic_note": str(m["logic_note"] or ""),
                "mention_price": round(safe_float(m.get("mention_price"), 0.0), 2),
                "cross_grade": str(m["cross_grade"]),
                "cross_reason": str(m["cross_reason"] or ""),
                **hindsight,
            }
        )

    out: list[dict[str, Any]] = []
    for c in clips:
        cid = str(c["clip_id"])
        out.append(
            {
                "clip_id": cid,
                "trade_date": str(c["trade_date"])[:10],
                "source_platform": str(c["source_platform"]),
                "author_name": str(c["author_name"]),
                "title": str(c["title"]),
                "raw_text": str(c["raw_text"] or "")[:400],
                "has_image": bool(c["has_image"]),
                "ai_summary": str(c["ai_summary"] or ""),
                "overall_stance": str(c["overall_stance"] or "中性观察"),
                "crowding_warning": str(c["crowding_warning"] or ""),
                "parse_engine": str(c["parse_engine"] or ""),
                "created_at": str(c["created_at"]),
                "mentions": by_clip.get(cid, []),
            }
        )
    return out


def delete_clip(db: DuckDBClient, user_id: str, clip_id: str) -> bool:
    eff_uid = user_id.strip()
    if not eff_uid:
        return False
    exists = db.fetch_scalar(
        "SELECT COUNT(*) FROM intel_clips WHERE clip_id = ? AND user_id = ?",
        [clip_id, eff_uid],
    )
    if not exists:
        return False
    db.execute("DELETE FROM intel_clip_mentions WHERE clip_id = ? AND user_id = ?", [clip_id, eff_uid])
    db.execute("DELETE FROM intel_clips WHERE clip_id = ? AND user_id = ?", [clip_id, eff_uid])
    write_audit_log(db, category="user_action", action="clip_delete", actor_user_id=eff_uid, resource_type="intel_clip", resource_id=clip_id)
    return True


def get_author_scorecard(db: DuckDBClient, user_id: str) -> list[dict[str, Any]]:
    """Aggregate clipped authors into a 3-day/5-day hindsight accuracy leaderboard."""
    eff_uid = user_id.strip()
    if not eff_uid:
        return []
    rows = db.fetchall_dicts(
        """
        SELECT c.author_name, c.source_platform, c.clip_id,
               m.symbol, m.name, m.trade_date, m.stance, m.mention_price, m.cross_grade
        FROM intel_clips c
        LEFT JOIN intel_clip_mentions m ON m.clip_id = c.clip_id
        WHERE c.user_id = ?
        ORDER BY c.created_at DESC
        """,
        [eff_uid],
    )
    if not rows:
        return []

    buckets: dict[str, dict[str, Any]] = {}
    for r in rows:
        author = str(r["author_name"] or "未署名博主")
        b = buckets.setdefault(
            author,
            {
                "author_name": author,
                "platforms": set(),
                "clip_ids": set(),
                "total_mentions": 0,
                "bull_mentions": 0,
                "crowded_trap_cnt": 0,
                "r3_list": [],
                "r5_list": [],
                "latest_list": [],
            },
        )
        b["platforms"].add(str(r["source_platform"] or "淘股吧"))
        b["clip_ids"].add(str(r["clip_id"]))
        if not r.get("symbol"):
            continue
        b["total_mentions"] += 1
        stance = str(r.get("stance") or "WATCH").upper()
        if str(r.get("cross_grade") or "") in ("一致防坑", "高位回避"):
            b["crowded_trap_cnt"] += 1
        if stance in ("BULL", "PULLBACK"):
            b["bull_mentions"] += 1
            h = _compute_hindsight_returns(
                db,
                str(r["symbol"]),
                str(r["trade_date"])[:10],
                safe_float(r.get("mention_price"), 0.0),
            )
            if h["ret_3d_pct"] is not None:
                b["r3_list"].append(h["ret_3d_pct"])
            if h["ret_5d_pct"] is not None:
                b["r5_list"].append(h["ret_5d_pct"])
            if h["latest_ret_pct"] is not None:
                b["latest_list"].append(h["latest_ret_pct"])

    scorecard: list[dict[str, Any]] = []
    for b in buckets.values():
        eval_list = b["r3_list"] or b["latest_list"]
        avg_3d = round(safe_div(sum(b["r3_list"]), len(b["r3_list"]), 0.0), 2) if b["r3_list"] else None
        avg_5d = round(safe_div(sum(b["r5_list"]), len(b["r5_list"]), 0.0), 2) if b["r5_list"] else None
        avg_latest = round(safe_div(sum(b["latest_list"]), len(b["latest_list"]), 0.0), 2) if b["latest_list"] else None
        win_rate = (
            round(safe_div(sum(1 for x in eval_list if x > 0), len(eval_list), 0.0) * 100.0, 1)
            if eval_list
            else None
        )

        if win_rate is None:
            verdict = "样本积累中"
            tone = "neutral"
        elif win_rate >= 60.0 and (avg_3d or avg_latest or 0.0) >= 2.0:
            verdict = "实战真核"
            tone = "up"
        elif win_rate <= 40.0 or (avg_3d or avg_latest or 0.0) <= -2.5:
            verdict = "反指警示"
            tone = "warn"
        else:
            verdict = "稳健参考"
            tone = "gold"

        scorecard.append(
            {
                "author_name": b["author_name"],
                "platforms": sorted(b["platforms"]),
                "clip_count": len(b["clip_ids"]),
                "total_mentions": b["total_mentions"],
                "bull_mentions": b["bull_mentions"],
                "crowded_trap_cnt": b["crowded_trap_cnt"],
                "evaluated_count": len(eval_list),
                "avg_ret_3d_pct": avg_3d,
                "avg_ret_5d_pct": avg_5d,
                "avg_latest_ret_pct": avg_latest,
                "win_rate_pct": win_rate,
                "verdict": verdict,
                "tone": tone,
            }
        )

    scorecard.sort(key=lambda x: (-(x["win_rate_pct"] if x["win_rate_pct"] is not None else -1), -x["clip_count"]))
    return scorecard
