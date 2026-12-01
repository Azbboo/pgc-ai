"""Dragon-Tiger List seat-to-hot-money attribution & authenticity section builder."""

from __future__ import annotations

from typing import Any

from app.domains.review.panoramic.helpers import _classify_seat, _norm_seat_name
from app.engines.seat_authenticity import verify_seat_authenticity
from app.services.market_data_service import normalize_symbol
from app.utils.math_safe import safe_div, safe_float


def _build_dragon_tiger_section(
    target_td: str,
    lhb_stocks: list[dict[str, Any]],
    lhb_seats: list[dict[str, Any]],
    hm_entries: list[tuple[str, str, str]],
    dir_map: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Join longhubang_stock + longhubang_seat + 121 hot-money traders with deduplicated net attribution."""
    # Filter out convertible bonds (11*, 12*) and ST stocks
    clean_stocks: dict[str, dict[str, Any]] = {}
    for st in lhb_stocks:
        code6 = str(st.get("symbol") or "").split(".")[0]
        name = str(st.get("name") or "")
        if not code6 or code6.startswith(("11", "12")) or "ST" in name.upper() or "退" in name:
            continue
        sym = normalize_symbol(code6)
        clean_stocks[code6] = {
            "symbol": sym,
            "code": code6,
            "name": name,
            "industry": str((dir_map.get(sym) or {}).get("industry") or "A股"),
            "close": round(safe_float(st.get("close"), 0.0), 2),
            "pct_chg": round(safe_float(st.get("pct_chg"), 0.0), 2),
            "turnover_rate": round(safe_float(st.get("turnover_rate"), 0.0), 1),
            "amount_yi": round(safe_float(st.get("amount"), 0.0) / 1e8, 2),
            "lhb_buy_yi": round(safe_float(st.get("lhb_buy"), 0.0) / 1e8, 2),
            "lhb_sell_yi": round(safe_float(st.get("lhb_sell"), 0.0) / 1e8, 2),
            "lhb_net_yi": round(safe_float(st.get("net_amount"), 0.0) / 1e8, 2),
            "lhb_amount_yi": round(safe_float(st.get("lhb_amount"), 0.0) / 1e8, 2),
            "lhb_ratio_pct": round(safe_float(st.get("amount_rate"), 0.0), 1),
            "reason": str(st.get("reason") or "异常波动上榜"),
        }

    # Group seats by stock code6
    seats_by_code: dict[str, dict[str, list[dict[str, Any]]]] = {}
    trader_desc_map: dict[str, str] = {}

    for r in lhb_seats:
        code6 = str(r.get("symbol") or "").split(".")[0]
        name = str(r.get("name") or "")
        if not code6 or code6.startswith(("11", "12")) or "ST" in name.upper() or "退" in name:
            continue
        seat_name = str(r.get("seat_name") or "").strip()
        role_type, trader_label, trader_desc = _classify_seat(seat_name, hm_entries)
        buy_wan = round(safe_float(r.get("buy"), 0.0) / 1e4, 1)
        sell_wan = round(safe_float(r.get("sell"), 0.0) / 1e4, 1)
        net_wan = round(safe_float(r.get("net_buy"), buy_wan * 1e4 - sell_wan * 1e4) / 1e4, 1)
        side_int = int(r.get("side") or 0)  # 0 = buy list, 1 = sell list

        if code6 not in clean_stocks:
            sym = normalize_symbol(code6)
            clean_stocks[code6] = {
                "symbol": sym,
                "code": code6,
                "name": name,
                "industry": str((dir_map.get(sym) or {}).get("industry") or "A股"),
                "close": 0.0,
                "pct_chg": 0.0,
                "turnover_rate": 0.0,
                "amount_yi": 0.0,
                "lhb_buy_yi": 0.0,
                "lhb_sell_yi": 0.0,
                "lhb_net_yi": 0.0,
                "lhb_amount_yi": 0.0,
                "lhb_ratio_pct": 0.0,
                "reason": str(r.get("reason") or "龙虎榜上榜"),
            }

        if trader_label and trader_desc:
            trader_desc_map[trader_label] = trader_desc

        bucket = seats_by_code.setdefault(code6, {"buy": [], "sell": []})
        seat_obj = {
            "seat_name": seat_name,
            "norm_seat_name": _norm_seat_name(seat_name),
            "trader_name": trader_label,
            "role_type": role_type,
            "buy_wan": buy_wan,
            "sell_wan": sell_wan,
            "net_wan": net_wan,
        }
        if side_int == 0:
            bucket["buy"].append(seat_obj)
        else:
            bucket["sell"].append(seat_obj)

    # Run 4-dimension authenticity verification per stock & deduplicate trader aggregation
    trader_stock_seen: dict[tuple[str, str], dict[str, Any]] = {}
    listed_stocks: list[dict[str, Any]] = []
    hotmoney_cnt = 0
    inst_cnt = 0
    lasa_cnt = 0
    suspect_warn_cnt = 0

    for code6, st in clean_stocks.items():
        sb = seats_by_code.get(code6) or {"buy": [], "sell": []}
        # Deduplicate seats by seat_name per side (some stocks have 2 LHB reasons on the same day)
        buy_dedup: dict[str, dict[str, Any]] = {}
        for item in sb["buy"]:
            sn = item["seat_name"]
            if sn not in buy_dedup or item["buy_wan"] > buy_dedup[sn]["buy_wan"]:
                buy_dedup[sn] = item
        sell_dedup: dict[str, dict[str, Any]] = {}
        for item in sb["sell"]:
            sn = item["seat_name"]
            if sn not in sell_dedup or item["sell_wan"] > sell_dedup[sn]["sell_wan"]:
                sell_dedup[sn] = item

        raw_buy_seats = sorted(buy_dedup.values(), key=lambda x: -x["buy_wan"])[:5]
        raw_sell_seats = sorted(sell_dedup.values(), key=lambda x: -x["sell_wan"])[:5]
        has_seats = bool(raw_buy_seats or raw_sell_seats)

        lasa_buys_raw = [s for s in raw_buy_seats if s["role_type"] == "LASA"]
        lasa_buy_wan = round(sum(s["buy_wan"] for s in lasa_buys_raw), 1)
        lasa_cnt_local = len(lasa_buys_raw)
        total_top5_buy = sum(s["buy_wan"] for s in raw_buy_seats)
        buy1_ratio = safe_div(raw_buy_seats[0]["buy_wan"], total_top5_buy, 0.0) if raw_buy_seats else 0.0

        # Check if Buy #1 is a solo famous hot-money seat without other hot-money/inst backing
        other_major_buyers = sum(
            1 for s in raw_buy_seats[1:] if s["role_type"] in ("HOT", "INST") and s["net_wan"] > 1000
        )

        buy_seats: list[dict[str, Any]] = []
        for rank_idx, s in enumerate(raw_buy_seats):
            auth = verify_seat_authenticity(
                role_type=s["role_type"],
                trader_name=s["trader_name"],
                norm_seat_name=s["norm_seat_name"],
                buy_wan=s["buy_wan"],
                sell_wan=s["sell_wan"],
                net_wan=s["net_wan"],
                is_buy_side=True,
                is_buy1_solo=(rank_idx == 0 and other_major_buyers == 0),
                buy1_ratio=buy1_ratio if rank_idx == 0 else 0.0,
                lasa_buy_seat_count=lasa_cnt_local,
                stock_amount_yi=st["amount_yi"],
                stock_pct_chg=st["pct_chg"],
                stock_turnover_rate=st["turnover_rate"],
            )
            buy_seats.append({**{k: s[k] for k in ("seat_name", "trader_name", "role_type", "buy_wan", "sell_wan", "net_wan")}, **auth})

        sell_seats: list[dict[str, Any]] = []
        for s in raw_sell_seats:
            auth = verify_seat_authenticity(
                role_type=s["role_type"],
                trader_name=s["trader_name"],
                norm_seat_name=s["norm_seat_name"],
                buy_wan=s["buy_wan"],
                sell_wan=s["sell_wan"],
                net_wan=s["net_wan"],
                is_buy_side=False,
                is_buy1_solo=False,
                buy1_ratio=0.0,
                lasa_buy_seat_count=lasa_cnt_local,
                stock_amount_yi=st["amount_yi"],
                stock_pct_chg=st["pct_chg"],
                stock_turnover_rate=st["turnover_rate"],
            )
            sell_seats.append({**{k: s[k] for k in ("seat_name", "trader_name", "role_type", "buy_wan", "sell_wan", "net_wan")}, **auth})

        # Aggregate named hot-money traders (deduplicated per stock, preserving verified authenticity)
        for s in buy_seats + sell_seats:
            if s["role_type"] == "HOT" and s["trader_name"]:
                key = (s["trader_name"], code6)
                prev = trader_stock_seen.get(key)
                if prev is None or (s["buy_wan"] + s["sell_wan"]) > (prev["buy_wan"] + prev["sell_wan"]):
                    trader_stock_seen[key] = {
                        "symbol": st["symbol"],
                        "code": code6,
                        "name": st["name"],
                        "pct_chg": st["pct_chg"],
                        "buy_wan": s["buy_wan"],
                        "sell_wan": s["sell_wan"],
                        "net_wan": s["net_wan"],
                        "side_label": "主买" if s["net_wan"] >= 200 else ("砸盘" if s["net_wan"] <= -200 else "做T"),
                        "auth_grade": s["auth_grade"],
                        "auth_label": s["auth_label"],
                        "auth_reason": s["auth_reason"],
                    }

        high_hot_buys = [s for s in buy_seats if s["role_type"] == "HOT" and s["auth_grade"] == "HIGH" and s["net_wan"] > 0]
        suspect_hot_buys = [s for s in buy_seats if s["role_type"] == "HOT" and s["auth_grade"] in ("SUSPECT", "SPOOF_RISK") and s["net_wan"] > 0]
        spoof_buys = [s for s in buy_seats if s["auth_grade"] == "SPOOF_RISK"]
        hot_sells = [s for s in sell_seats if s["role_type"] == "HOT" and s["net_wan"] < 0]
        quant_buys = [s for s in buy_seats if s["auth_grade"] == "MIXED_QUANT" and s["buy_wan"] > 0]

        unique_high_hot_names = list(dict.fromkeys(s["trader_name"] for s in high_hot_buys))
        unique_suspect_names = list(dict.fromkeys(s["trader_name"] for s in suspect_hot_buys))

        high_inst_buy = sum(s["buy_wan"] for s in buy_seats if s["role_type"] == "INST" and s["auth_grade"] == "HIGH")
        high_inst_sell = sum(s["sell_wan"] for s in sell_seats if s["role_type"] == "INST" and s["auth_grade"] == "HIGH")
        inst_buy_all = sum(s["buy_wan"] for s in buy_seats if s["role_type"] == "INST")
        inst_sell_all = sum(s["sell_wan"] for s in sell_seats if s["role_type"] == "INST")
        inst_net = round(inst_buy_all - inst_sell_all, 1)
        high_inst_net = round(high_inst_buy - high_inst_sell, 1)

        hot_tags: list[str] = []
        for s in high_hot_buys[:3]:
            val = f"+{s['net_wan']/10000:.2f}亿" if abs(s["net_wan"]) >= 10000 else f"+{s['net_wan']:.0f}万"
            hot_tags.append(f"真·{s['trader_name']} {val}")
        for s in suspect_hot_buys[:2]:
            val = f"+{s['net_wan']:.0f}万"
            prefix = "套壳疑·" if s["auth_grade"] == "SPOOF_RISK" else "蹭席疑·"
            hot_tags.append(f"{prefix}{s['trader_name']} {val}")
        if quant_buys:
            q_sum = sum(q["buy_wan"] for q in quant_buys)
            hot_tags.append(f"混居/量化 +{q_sum/10000:.2f}亿" if q_sum >= 10000 else f"混居/量化 +{q_sum:.0f}万")
        for s in hot_sells[:2]:
            val = f"{s['net_wan']/10000:.2f}亿" if abs(s["net_wan"]) >= 10000 else f"{s['net_wan']:.0f}万"
            hot_tags.append(f"{s['trader_name']} {val}")

        spoof_warning = ""
        if spoof_buys:
            spoof_warning = spoof_buys[0]["auth_reason"]
        elif suspect_hot_buys and not high_hot_buys:
            spoof_warning = suspect_hot_buys[0]["auth_reason"]

        if has_seats:
            if spoof_buys and not unique_high_hot_names and high_inst_net < 2000:
                cat, stag, stone = "suspect", "警惕套壳诱多", "down"
                suspect_warn_cnt += 1
                if lasa_cnt_local >= 2:
                    lasa_cnt += 1
                verdict = spoof_buys[0]["auth_reason"]
            elif lasa_cnt_local >= 2 and not unique_high_hot_names and high_inst_net < 1500:
                cat, stag, stone = "lasa", "拉萨天团接盘警惕", "down"
                lasa_cnt += 1
                verdict = f"买方出现 {lasa_cnt_local} 个拉萨散户席位接盘（共{lasa_buy_wan:.0f}万），缺乏高可信主力合力，次日切忌无脑接力。"
            elif high_inst_net >= 3000 and len(unique_high_hot_names) >= 1:
                cat, stag, stone = "inst", "真机构+游资共振", "up"
                inst_cnt += 1
                hotmoney_cnt += 1
                verdict = f"高可信机构净买 {high_inst_net/10000:.2f} 亿叠加真主力「{unique_high_hot_names[0]}」合力主攻，资金成色硬，看趋势延续。"
            elif high_inst_net >= 2500:
                cat, stag, stone = "inst", "机构主买趋势", "optic"
                inst_cnt += 1
                verdict = f"高可信机构席位单向净买入 {high_inst_net/10000:.2f} 亿主导盘面，更偏波段趋势承接，适合回踩均线低吸。"
            elif len(unique_high_hot_names) >= 2:
                cat, stag, stone = "hotmoney", "真游资合力主封", "up"
                hotmoney_cnt += 1
                names = "+".join(unique_high_hot_names[:2])
                verdict = f"{names} 等高可信一线游资均达常态体量合力主封，无对倒做T，明日盯紧早盘竞价能否弱转强。"
            elif len(unique_high_hot_names) == 1 and buy1_ratio >= 0.45:
                cat, stag, stone = "hotmoney", "买一独大防核", "gold"
                hotmoney_cnt += 1
                verdict = f"真主力「{unique_high_hot_names[0]}」大额主买但买一占比偏高（{buy1_ratio*100:.0f}%），谨防次日独大兑现，先看承接再动手。"
            elif len(unique_high_hot_names) == 1:
                cat, stag, stone = "hotmoney", "高可信游资主攻", "up"
                hotmoney_cnt += 1
                verdict = f"「{unique_high_hot_names[0]}」达常规体量单向主买，可信度高，配合板块持续性观察次日溢价。"
            elif len(unique_suspect_names) >= 1 and not unique_high_hot_names:
                cat, stag, stone = "suspect", "疑似蹭席慎追", "gold"
                suspect_warn_cnt += 1
                verdict = f"虽出现「{'、'.join(unique_suspect_names[:2])}」同营业部，但动用金额远低于大佬常态或标的不符，大概率属蹭席小单，切勿盲目抬轿。"
            elif len(quant_buys) >= 1 and not unique_high_hot_names:
                cat, stag, stone = "mixed", "量化/混居主导防砸", "gold"
                q_sum = sum(q["buy_wan"] for q in quant_buys)
                verdict = f"买榜由 {len(quant_buys)} 路量化/混居席位主导（买入 {q_sum/10000:.2f} 亿），次日竞价极易高开砸盘兑现，严禁盲目追高。"
            elif len(hot_sells) >= 1 and st["lhb_net_yi"] < 0:
                cat, stag, stone = "lasa" if lasa_cnt_local >= 1 else "mixed", "游资兑现派发", "down"
                if lasa_cnt_local >= 1:
                    lasa_cnt += 1
                verdict = f"{hot_sells[0]['trader_name']} 逢高兑现离场，净额转负，短期先规避高位派发风险。"
            elif st["lhb_net_yi"] >= 0.3:
                cat, stag, stone = "mixed", "资金合力净买", "gold"
                verdict = f"龙虎榜整体净买 +{st['lhb_net_yi']:.2f} 亿，买盘占优，结合板块多日趋势决定去留。"
            else:
                cat, stag, stone = "mixed", "分歧对倒换手", "optic"
                verdict = f"买卖席位均衡博弈（换手 {st['turnover_rate']:.1f}%），方向待明日早盘承接表态。"
        else:
            if st["lhb_net_yi"] >= 0.8:
                cat, stag, stone = "hotmoney", "大额净买主攻", "up"
                hotmoney_cnt += 1
                verdict = f"龙虎榜大幅净买入 +{st['lhb_net_yi']:.2f} 亿（占成交 {st['lhb_ratio_pct']:.1f}%），资金抢筹意图明确。"
            elif st["lhb_net_yi"] <= -0.8:
                cat, stag, stone = "mixed", "大额派发出逃", "down"
                verdict = f"龙虎榜大额净卖出 {st['lhb_net_yi']:.2f} 亿，高位筹码兑现明显，严防次日低开惯性下杀。"
            else:
                cat, stag, stone = "mixed", "放量异动上榜", "optic"
                verdict = f"换手率 {st['turnover_rate']:.1f}%，上榜净额 {st['lhb_net_yi']:+.2f} 亿，等待次日承接确认方向。"

        listed_stocks.append(
            {
                **st,
                "has_seats": has_seats,
                "category": cat,
                "structure_tag": stag,
                "structure_tone": stone,
                "verdict": verdict,
                "hot_money_tags": hot_tags,
                "inst_net_wan": inst_net,
                "lasa_buy_wan": lasa_buy_wan,
                "lasa_seat_count": lasa_cnt_local,
                "high_conf_hot_count": len(unique_high_hot_names),
                "suspect_seat_count": len(suspect_hot_buys),
                "quant_seat_count": len(quant_buys),
                "spoof_warning": spoof_warning,
                "buy_seats": buy_seats,
                "sell_seats": sell_seats,
            }
        )

    # Aggregate active named hot-money traders with overall authenticity grade
    traders_agg: dict[str, dict[str, Any]] = {}
    for (tname, _c6), item in trader_stock_seen.items():
        agg = traders_agg.setdefault(
            tname,
            {
                "name": tname,
                "style_note": (trader_desc_map.get(tname) or "知名一线活跃游资")[:48],
                "buy_wan": 0.0,
                "sell_wan": 0.0,
                "net_buy_wan": 0.0,
                "high_conf_count": 0,
                "suspect_count": 0,
                "stocks": [],
            },
        )
        agg["buy_wan"] = round(agg["buy_wan"] + item["buy_wan"], 1)
        agg["sell_wan"] = round(agg["sell_wan"] + item["sell_wan"], 1)
        agg["net_buy_wan"] = round(agg["net_buy_wan"] + item["net_wan"], 1)
        if item["auth_grade"] == "HIGH":
            agg["high_conf_count"] += 1
        elif item["auth_grade"] in ("SUSPECT", "SPOOF_RISK", "MIXED_QUANT"):
            agg["suspect_count"] += 1
        agg["stocks"].append(item)

    active_traders: list[dict[str, Any]] = []
    high_conf_traders_cnt = 0
    for agg in traders_agg.values():
        agg["stocks"].sort(key=lambda x: -abs(x["net_wan"]))
        nb = agg["net_buy_wan"]
        if nb >= 500:
            agg["action_tag"] = "主买进攻"
        elif nb <= -500:
            agg["action_tag"] = "兑现砸盘"
        else:
            agg["action_tag"] = "分歧做T"
        if agg["high_conf_count"] > 0:
            agg["auth_grade"] = "HIGH"
            agg["auth_label"] = "高可信真席"
            high_conf_traders_cnt += 1
        elif any(x["auth_grade"] == "SPOOF_RISK" for x in agg["stocks"]):
            agg["auth_grade"] = "SPOOF_RISK"
            agg["auth_label"] = "警惕套壳"
        elif any(x["auth_grade"] == "MIXED_QUANT" for x in agg["stocks"]):
            agg["auth_grade"] = "MIXED_QUANT"
            agg["auth_label"] = "混居做T"
        else:
            agg["auth_grade"] = "SUSPECT"
            agg["auth_label"] = "疑似蹭席"
        active_traders.append(agg)

    active_traders.sort(
        key=lambda x: (
            0 if x["auth_grade"] == "HIGH" else 1,
            -(abs(x["net_buy_wan"]) + x["buy_wan"] * 0.3),
        )
    )
    active_traders = active_traders[:14]

    # Sort listed stocks: prioritize high-confidence real hot-money / seats + big LHB turnover
    listed_stocks.sort(
        key=lambda x: (
            0 if x["has_seats"] else 1,
            0 if x["high_conf_hot_count"] > 0 or abs(x["inst_net_wan"]) >= 2500 else 1,
            -max(x["lhb_amount_yi"], abs(x["lhb_net_yi"])),
        )
    )
    listed_stocks = listed_stocks[:26]

    return {
        "data_date": target_td,
        "has_seat_detail": any(x["has_seats"] for x in listed_stocks),
        "summary_stats": {
            "total_stocks": len(clean_stocks),
            "hotmoney_buy_stocks": hotmoney_cnt,
            "inst_buy_stocks": inst_cnt,
            "lasa_warn_stocks": lasa_cnt,
            "suspect_warn_stocks": suspect_warn_cnt,
            "active_traders_count": len(active_traders),
            "high_conf_traders_count": high_conf_traders_cnt,
        },
        "active_traders": active_traders,
        "listed_stocks": listed_stocks,
    }


