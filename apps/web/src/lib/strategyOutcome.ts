/** 仅以已平仓净收益判断大面。 */
export function isRealizedBigLoss(value: number | null | undefined) {
  return value != null && Number.isFinite(value) && value <= -4;
}
