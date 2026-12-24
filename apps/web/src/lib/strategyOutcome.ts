/** 仅以已平仓净收益判断大面。 */
export function isRealizedBigLoss(value: number | null | undefined) {
  return value != null && Number.isFinite(value) && value <= -4;
}

const exitLabels = new Map([
  ["HARD_STOP", "盘中硬止损"],
  ["BE_STOP", "保本防守离场"],
  ["STRUCT_STOP", "收盘结构止损"],
  ["EARLY_WEAK", "早期弱势提前离场"],
  ["TRAIL_TP", "分批后移动止盈"],
  ["TIME", "周期到期兑现"],
]);

export function strategyExitLabel(value?: string | null) {
  const reason = value?.trim() || "";
  return exitLabels.get(reason) ?? (/[\u4e00-\u9fff]/.test(reason) ? reason : "");
}
