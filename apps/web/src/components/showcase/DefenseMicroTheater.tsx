import { BellRing, ShieldCheck } from "lucide-react";

// Fixed illustration in chart coordinates. This component never reads or
// writes a quote, position, alert or trading plan.
const candles = [
  [117, 105, 98, 124], [106, 111, 100, 117], [110, 99, 96, 114], [99, 83, 79, 105],
  [85, 91, 80, 98], [90, 98, 86, 102], [98, 86, 83, 104], [85, 77, 69, 88],
  [76, 82, 73, 89], [82, 72, 68, 84], [72, 58, 53, 79], [57, 48, 43, 61],
  [47, 54, 42, 57], [54, 39, 35, 55], [39, 31, 23, 44], [30, 22, 19, 36],
];

const bands = [
  { y: 15, color: "var(--up)", label: "目标区 +15.8%" },
  { y: 102, color: "var(--gold)", label: "入场带" },
  { y: 131, color: "var(--down)", label: "防守线 -5.2%" },
];

export function DefenseMicroTheater({ progress = 1 }: { progress?: number }) {
  const count = Math.min(candles.length, 6 + Math.floor(progress * 13));
  const locked = progress >= 0.54;
  const ratio = (2.64 + 0.4 * Math.min(1, progress * 3)).toFixed(2);
  const stop = 131 - 29 * Math.max(0, Math.min(1, (progress - 0.54) * 6));
  return (
    <div className="flex min-h-[252px] flex-col gap-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <b>图上战术卡尺</b>
        <span className="font-mono-num rounded-full border border-gold/40 bg-gold/5 px-2 py-1 text-[11px] tabular-nums text-gold">
          盈亏比 {ratio}:1 · 建议 1,400股 · 22.4%
        </span>
      </div>
      <div className="pgc-optic-grid relative flex-1 overflow-hidden rounded border border-hairline bg-app">
        <svg
          className="absolute inset-0 h-full w-full"
          viewBox="0 0 460 150"
          preserveAspectRatio="none"
          role="img"
          aria-label="示例走势从入场带上行至目标区，防守线上移至成本价"
        >
          {bands.map(({ color, y }) => (
            <g key={y}>
              <rect width="460" y={y - 9} height="18" fill={color} opacity=".1" />
              <path d={`M0 ${y}H460`} stroke={color} opacity=".55" strokeDasharray="4 3" />
            </g>
          ))}
          {candles.slice(0, count).map(([open, close, high, low], i) => {
            const x = 12 + i * 18;
            const color = close < open ? "var(--up)" : "var(--down)";
            return (
              <g key={x} stroke={color} fill={color}>
                <line x1={x} y1={high} x2={x} y2={low} />
                <rect x={x - 4} y={Math.min(open, close)} width="8" height={Math.abs(open - close)} />
              </g>
            );
          })}
          <path d="M288 15h10v87h-10" stroke="var(--gold)" fill="none" />
          <path d={`M0 ${stop}H298V102`} stroke="var(--down)" strokeWidth="1.6" fill="none" />
          <circle cx="298" cy={stop} r="3" fill="var(--down)" />
        </svg>
        {bands.map(({ y, label, color }) => (
          <span
            key={y}
            style={{ top: `${y / 1.5}%`, borderColor: color }}
            className="font-mono-num absolute right-1 -translate-y-1/2 border-r-2 bg-panel px-1.5 py-0.5 text-[10px] tabular-nums sm:right-3 sm:text-xs"
          >
            {locked && y === 102 ? "入场带 · 保本" : locked && y === 131 ? "原防守线 -5.2%" : label}
          </span>
        ))}
      </div>
      <div className="flex items-center justify-center gap-2 py-1.5 font-semibold">
        {locked ? <ShieldCheck size={15} className="text-gold" /> : <BellRing size={15} className="text-optic" />}
        {locked ? "+10% 锁半仓 · 防守线上移保本" : "入场/防守双价提醒已挂载"}
      </div>
    </div>
  );
}
