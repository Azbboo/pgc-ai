export function reviewMetric(value: number | null | undefined, digits = 0, unit = "", signed = false, scale = 1) {
  if (value == null || !Number.isFinite(value) || !Number.isFinite(scale) || scale <= 0) return "待补";
  return `${signed && value > 0 ? "+" : ""}${(value / scale).toFixed(digits)}${unit}`;
}

export function modelCap(value: number | null) {
  return value == null ? "样本不足" : `情景参考 ≤ ${value}%`;
}
