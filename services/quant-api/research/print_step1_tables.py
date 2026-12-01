"""Pretty-print detailed Step 1 anatomy comparisons and IS meta-feature slices."""

from __future__ import annotations

import json
from pathlib import Path

RES_PATH = Path(__file__).resolve().parents[1] / "data" / "research_cache" / "step1_anatomy_results.json"


def main() -> None:
    d = json.loads(RES_PATH.read_text(encoding="utf-8"))

    print("=== 1. ARCHETYPE FEATURE COMPARE (IS, Universe A) ===")
    for pb in ["爆发池", "趋势池", "双池共振"]:
        a = d["anatomy_all"][f"{pb}_IS"]
        print(f"\n--- {pb} IS (n_full={a['n_full']}) ---")
        print("Archetypes:", a["archetype_pcts"], "| wash_med_mae:", a["wash_mae_before_peak_med"], "| wash_med_day:", a["wash_trough_day_med"])
        print(f"{'Feature':26s} {'直接起飞':>10s} {'先洗后飞':>10s} {'真死破位':>10s}")
        for feat, vals in a.get("archetype_feature_compare", {}).items():
            print(f"{feat:26s} {str(vals.get('直接起飞')):>10s} {str(vals.get('先洗后飞')):>10s} {str(vals.get('真死破位')):>10s}")

    print("\n=== 2. UNIVERSE B (主创 < 100元) COMPARISON ===")
    for pb in ["爆发池", "趋势池", "双池共振"]:
        a = d["anatomy_sub100"][f"{pb}_ALL"]
        print(f"[{pb} Sub100] n={a['n_full']} | MFE中位={a['mfe_h_med']}% (>=15%:{a['pct_mfe_ge15']}%) | MAE中位={a['mae_h_med']}% | 原型={a['archetype_pcts']}")

    print("\n=== 3. META-FEATURE SLICES (STRICTLY IS) ===")
    for pb in ["爆发池", "趋势池"]:
        print(f"\n================ {pb} (IS) ================")
        for dim, rows in d["meta_slices_is"][pb].items():
            print(f"\n  [{dim}]")
            print(f"  {'Group':24s} {'N':>5s} {'MFE>=15%':>9s} {'飞+洗飞%':>9s} {'真死%':>7s} {'T+5均':>7s} {'T+10均':>7s} {'T3_MAE':>7s}")
            for r in rows:
                print(
                    f"  {r['group']:24s} {r['n']:5d} {r['mfe_ge15_pct']:8.1f}% {r['fly_plus_wash_pct']:8.1f}% "
                    f"{r['dead_pct']:6.1f}% {r['ret_ep_t5_mean']:+6.2f}% {r['ret_ep_t10_mean']:+6.2f}% {r['mae_t3_med']:+6.2f}%"
                )


if __name__ == "__main__":
    main()
