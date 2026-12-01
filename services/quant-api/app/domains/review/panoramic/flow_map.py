"""Hot-money capital flow map (institution / north / hot-money / Lasa) builder."""

from __future__ import annotations

from typing import Any

from app.utils.math_safe import safe_float


def _build_flow_map(
    target_td: str,
    dragon_tiger: dict[str, Any],
    mainlines: list[dict[str, Any]],
    mem_map: dict[str, list[str]],
) -> dict[str, Any]:
    """Build 3-column Capital Camp -> Theme (with 5-tier truth tag) -> Stock Flow Graph."""
    listed = dragon_tiger.get("listed_stocks") or []
    if not listed:
        return {
            "trade_date": target_td,
            "summary": {
                "high_conf_links": 0,
                "suspect_links": 0,
                "quant_links": 0,
                "lasa_links": 0,
                "buy_total_yi": 0.0,
                "sell_total_yi": 0.0,
            },
            "capital_nodes": [],
            "theme_nodes": [],
            "stock_nodes": [],
            "links": [],
        }

    # Build symbol -> mainline theme lookup (preferring real theme_members_cache, then industry fuzzy match)
    ml_by_sym: dict[str, dict[str, Any]] = {m["theme_symbol"]: m for m in mainlines}
    stock_to_ml: dict[str, dict[str, Any]] = {}
    for ml in mainlines:
        tsym = ml["theme_symbol"]
        for s in mem_map.get(tsym, []):
            stock_to_ml.setdefault(s, ml)
        for rl in ml.get("roles", []):
            stock_to_ml.setdefault(rl["symbol"], ml)

    def _resolve_theme_for_stock(st: dict[str, Any]) -> dict[str, Any]:
        sym = st["symbol"]
        if sym in stock_to_ml:
            ml = stock_to_ml[sym]
            te = ml.get("trend_evidence") or {}
            return {
                "id": f"thm_{ml['theme_symbol']}",
                "label": ml["theme_name"],
                "tier_tag": ml["tier_tag"],
                "trend_pos": ml.get("trend_pos", "震荡整理"),
                "pct_chg": ml["pct_chg"],
                "cum_5d_pct": safe_float(te.get("cum_5d_pct"), ml["pct_chg"]),
                "cum_10d_pct": safe_float(te.get("cum_10d_pct"), ml["pct_chg"]),
            }
        ind = str(st.get("industry") or "其他轮动").strip() or "其他轮动"
        for ml in ml_by_sym.values():
            tname = ml["theme_name"]
            if tname in ind or (len(ind) >= 2 and ind[:2] in tname):
                te = ml.get("trend_evidence") or {}
                return {
                    "id": f"thm_{ml['theme_symbol']}",
                    "label": tname,
                    "tier_tag": ml["tier_tag"],
                    "trend_pos": ml.get("trend_pos", "震荡整理"),
                    "pct_chg": ml["pct_chg"],
                    "cum_5d_pct": safe_float(te.get("cum_5d_pct"), ml["pct_chg"]),
                    "cum_10d_pct": safe_float(te.get("cum_10d_pct"), ml["pct_chg"]),
                }
        return {
            "id": f"thm_ind_{ind}",
            "label": ind,
            "tier_tag": "支线轮动",
            "trend_pos": "震荡整理",
            "pct_chg": st["pct_chg"],
            "cum_5d_pct": st["pct_chg"],
            "cum_10d_pct": st["pct_chg"],
        }

    # Build raw links from seats (or fallback to net LHB flow if seats unavailable on that stock)
    cap_nodes_map: dict[str, dict[str, Any]] = {}
    theme_nodes_map: dict[str, dict[str, Any]] = {}
    stock_nodes_map: dict[str, dict[str, Any]] = {}
    links_dedup: dict[tuple[str, str, str], dict[str, Any]] = {}

    stocks_with_seats = [s for s in listed if s.get("has_seats")]
    source_stocks = stocks_with_seats[:16] if stocks_with_seats else listed[:12]

    for st in source_stocks:
        thm = _resolve_theme_for_stock(st)
        tid = thm["id"]
        sid = f"stk_{st['symbol']}"

        seat_entries: list[tuple[dict[str, Any], str]] = []
        for s in st.get("buy_seats", []):
            if s["buy_wan"] >= 300 and (s["role_type"] in ("HOT", "INST", "NORTH", "QUANT", "LASA") or s["auth_grade"] != "NORMAL"):
                seat_entries.append((s, "BUY"))
        for s in st.get("sell_seats", []):
            if s["sell_wan"] >= 300 and (s["role_type"] in ("HOT", "INST", "NORTH", "QUANT", "LASA") or s["auth_grade"] != "NORMAL"):
                seat_entries.append((s, "SELL"))

        if not seat_entries and not st.get("has_seats") and abs(st["lhb_net_yi"]) >= 0.35:
            # Fallback summary link when per-stock seat details are not yet published
            direction = "BUY" if st["lhb_net_yi"] >= 0 else "SELL"
            amt_w = round(abs(st["lhb_net_yi"]) * 10000.0, 1)
            cid = "cap_龙虎榜大额主力"
            cap_nodes_map.setdefault(
                cid,
                {
                    "id": cid,
                    "label": "龙虎榜主力净额",
                    "group": "HOT_HIGH",
                    "group_label": "高可信主力",
                    "auth_grade": "HIGH",
                    "auth_label": "高可信真席",
                    "net_wan": 0.0,
                    "gross_wan": 0.0,
                    "stocks_set": set(),
                },
            )
            cap_nodes_map[cid]["net_wan"] += amt_w if direction == "BUY" else -amt_w
            cap_nodes_map[cid]["gross_wan"] += amt_w
            cap_nodes_map[cid]["stocks_set"].add(st["symbol"])
            theme_nodes_map.setdefault(tid, {**thm, "net_wan": 0.0})
            theme_nodes_map[tid]["net_wan"] += amt_w if direction == "BUY" else -amt_w
            stock_nodes_map.setdefault(
                sid,
                {
                    "id": sid,
                    "symbol": st["symbol"],
                    "code": st["code"],
                    "name": st["name"],
                    "theme_id": tid,
                    "pct_chg": st["pct_chg"],
                    "lhb_net_yi": st["lhb_net_yi"],
                    "structure_tag": st["structure_tag"],
                    "structure_tone": st["structure_tone"],
                    "high_conf_count": st.get("high_conf_hot_count", 0),
                    "suspect_count": st.get("suspect_seat_count", 0),
                },
            )
            links_dedup[(cid, sid, direction)] = {
                "id": f"lnk_{len(links_dedup)+1}",
                "capital_id": cid,
                "theme_id": tid,
                "stock_id": sid,
                "symbol": st["symbol"],
                "stock_name": st["name"],
                "direction": direction,
                "amount_wan": amt_w,
                "auth_grade": "HIGH",
                "auth_label": "高可信主力",
                "auth_reason": st["verdict"],
            }
            continue

        for s, direction in seat_entries:
            role = s["role_type"]
            grade = s["auth_grade"]
            amt_w = s["buy_wan"] if direction == "BUY" else s["sell_wan"]

            if role == "LASA":
                cid, clabel, cgrp, cgrp_lbl = "cap_拉萨天团", "拉萨天团(散户)", "LASA", "拉萨天团"
            elif role == "INST" and grade == "HIGH":
                cid, clabel, cgrp, cgrp_lbl = "cap_机构专用", "机构专用(真)", "INST_NORTH", "机构/北向"
            elif role == "NORTH":
                cid, clabel, cgrp, cgrp_lbl = "cap_北向通道", "北向通道", "INST_NORTH", "机构/北向"
            elif grade == "MIXED_QUANT" or role == "QUANT":
                qname = s["trader_name"] or "量化/混居席"
                if "机构" in qname or role == "INST":
                    qname = "假机构/做T席"
                cid, clabel, cgrp, cgrp_lbl = f"cap_q_{qname}", qname, "QUANT_SUSPECT", "量化/蹭席"
            elif role == "HOT" and grade == "HIGH":
                tname = s["trader_name"]
                cid, clabel, cgrp, cgrp_lbl = f"cap_h_{tname}", tname, "HOT_HIGH", "高可信游资"
            else:
                tname = s["trader_name"] or "疑似蹭席"
                prefix = "套壳疑·" if grade == "SPOOF_RISK" else "蹭席疑·"
                cid, clabel, cgrp, cgrp_lbl = f"cap_s_{tname}", f"{prefix}{tname}", "QUANT_SUSPECT", "量化/蹭席"

            # Deduplicate same (capital, stock, direction) by keeping larger amount
            lkey = (cid, sid, direction)
            prev_l = links_dedup.get(lkey)
            if prev_l is None:
                links_dedup[lkey] = {
                    "id": f"lnk_{len(links_dedup)+1}",
                    "capital_id": cid,
                    "theme_id": tid,
                    "stock_id": sid,
                    "symbol": st["symbol"],
                    "stock_name": st["name"],
                    "direction": direction,
                    "amount_wan": round(amt_w, 1),
                    "auth_grade": grade,
                    "auth_label": s["auth_label"],
                    "auth_reason": s["auth_reason"],
                }
            else:
                prev_l["amount_wan"] = round(prev_l["amount_wan"] + amt_w, 1)

            cap_node = cap_nodes_map.setdefault(
                cid,
                {
                    "id": cid,
                    "label": clabel,
                    "group": cgrp,
                    "group_label": cgrp_lbl,
                    "auth_grade": grade,
                    "auth_label": s["auth_label"],
                    "net_wan": 0.0,
                    "gross_wan": 0.0,
                    "stocks_set": set(),
                },
            )
            cap_node["net_wan"] = round(cap_node["net_wan"] + (amt_w if direction == "BUY" else -amt_w), 1)
            cap_node["gross_wan"] = round(cap_node["gross_wan"] + amt_w, 1)
            cap_node["stocks_set"].add(st["symbol"])

            theme_nodes_map.setdefault(tid, {**thm, "net_wan": 0.0})
            theme_nodes_map[tid]["net_wan"] = round(
                theme_nodes_map[tid]["net_wan"] + (amt_w if direction == "BUY" else -amt_w), 1
            )

            stock_nodes_map.setdefault(
                sid,
                {
                    "id": sid,
                    "symbol": st["symbol"],
                    "code": st["code"],
                    "name": st["name"],
                    "theme_id": tid,
                    "pct_chg": st["pct_chg"],
                    "lhb_net_yi": st["lhb_net_yi"],
                    "structure_tag": st["structure_tag"],
                    "structure_tone": st["structure_tone"],
                    "high_conf_count": st.get("high_conf_hot_count", 0),
                    "suspect_count": st.get("suspect_seat_count", 0),
                },
            )

    cap_nodes = []
    for cn in cap_nodes_map.values():
        nw = cn["net_wan"]
        act = "BUY" if nw > 300 else ("SELL" if nw < -300 else "MIXED")
        cap_nodes.append(
            {
                "id": cn["id"],
                "label": cn["label"],
                "group": cn["group"],
                "group_label": cn["group_label"],
                "auth_grade": cn["auth_grade"],
                "auth_label": cn["auth_label"],
                "net_wan": cn["net_wan"],
                "gross_wan": cn["gross_wan"],
                "action": act,
                "stock_count": len(cn["stocks_set"]),
            }
        )
    # Trim to crisp visual density while guaranteeing all 4 capital tiers (incl. Lasa!) are represented
    hot_high_nodes = sorted([c for c in cap_nodes if c["group"] == "HOT_HIGH"], key=lambda x: -x["gross_wan"])[:7]
    inst_nodes = sorted([c for c in cap_nodes if c["group"] == "INST_NORTH"], key=lambda x: -x["gross_wan"])[:2]
    quant_susp_nodes = sorted([c for c in cap_nodes if c["group"] == "QUANT_SUSPECT"], key=lambda x: -x["gross_wan"])[:5]
    lasa_nodes = sorted([c for c in cap_nodes if c["group"] == "LASA"], key=lambda x: -x["gross_wan"])[:1]
    cap_nodes = hot_high_nodes + inst_nodes + quant_susp_nodes + lasa_nodes
    valid_cap_ids = {c["id"] for c in cap_nodes}

    links = [lnk for lnk in links_dedup.values() if lnk["capital_id"] in valid_cap_ids]
    links.sort(key=lambda x: -x["amount_wan"])
    links = links[:42]

    used_cap_ids = {lnk["capital_id"] for lnk in links}
    used_thm_ids = {lnk["theme_id"] for lnk in links}
    used_stk_ids = {lnk["stock_id"] for lnk in links}

    cap_nodes = [c for c in cap_nodes if c["id"] in used_cap_ids]
    theme_nodes = sorted(
        [t for t in theme_nodes_map.values() if t["id"] in used_thm_ids],
        key=lambda x: -abs(x["net_wan"]),
    )
    stock_nodes = sorted(
        [s for s in stock_nodes_map.values() if s["id"] in used_stk_ids],
        key=lambda x: (-x["high_conf_count"], -abs(x["lhb_net_yi"])),
    )

    buy_total_yi = round(sum(lnk["amount_wan"] for lnk in links if lnk["direction"] == "BUY") / 10000.0, 2)
    sell_total_yi = round(sum(lnk["amount_wan"] for lnk in links if lnk["direction"] == "SELL") / 10000.0, 2)

    return {
        "trade_date": target_td,
        "summary": {
            "high_conf_links": sum(1 for lnk in links if lnk["auth_grade"] == "HIGH"),
            "suspect_links": sum(1 for lnk in links if lnk["auth_grade"] in ("SUSPECT", "SPOOF_RISK")),
            "quant_links": sum(1 for lnk in links if lnk["auth_grade"] == "MIXED_QUANT"),
            "lasa_links": sum(1 for lnk in links if lnk["auth_grade"] == "LASA"),
            "buy_total_yi": buy_total_yi,
            "sell_total_yi": sell_total_yi,
        },
        "capital_nodes": cap_nodes,
        "theme_nodes": theme_nodes,
        "stock_nodes": stock_nodes,
        "links": links,
    }


