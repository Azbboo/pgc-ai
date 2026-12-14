import { fmtPrice } from "@/lib/formatters";
import { signedPct } from "./TacticalCaliperHud";
import { positivePrice, projectBandRects, type TacticalLevels, type TacticalMetrics } from "./tacticalModel";
import styles from "./TacticalLayer.module.css";

type Props = {
  levels: TacticalLevels;
  metrics: TacticalMetrics;
  project: (price: number) => number | null;
  height: number;
};

export function TacticalBandsOverlay({ levels, metrics, project, height }: Props) {
  if (!positivePrice(height)) return null;
  const { profitBand, entryBand, stopBand } = projectBandRects(levels, project, height);
  const { rewardPct, riskPct } = metrics;
  const cost = positivePrice(levels.cost) ? project(levels.cost) : null;
  return (
    <div className={`${styles.bands} font-mono-num tabular-nums`} aria-hidden>
      {profitBand && (
        <div className={styles.profit} style={profitBand}>
          {profitBand.height >= 18 && rewardPct !== null && <span>目标 {signedPct(rewardPct)}</span>}
        </div>
      )}
      {entryBand && (
        <div className={styles.entry} style={entryBand}>
          {entryBand.height >= 16 && <span>入场带</span>}
        </div>
      )}
      {stopBand && (
        <div className={styles.stop} style={stopBand}>
          {stopBand.height >= 18 && riskPct !== null && <span>风险 {signedPct(-riskPct)}</span>}
        </div>
      )}
      {cost !== null &&
        Number.isFinite(cost) &&
        cost >= 0 &&
        cost <= height &&
        positivePrice(levels.cost) && (
          <div className={styles.cost} style={{ top: cost }}>
            <span style={{ top: Math.min(height - 18, Math.max(0, cost - 9)) - cost }}>
              持仓均价 {fmtPrice(levels.cost)}
            </span>
          </div>
        )}
    </div>
  );
}
