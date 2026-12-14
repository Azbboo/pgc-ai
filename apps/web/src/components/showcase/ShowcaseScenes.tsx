import { Crosshair, MapPin, ScanLine, ShieldCheck } from "lucide-react";

const candidates = [
  { name: "算力液冷核心", change: "+3.42%", note: "竞价承接增强", score: 88, signal: "战术推演", path: "0,26 9,23 18,24 28,17 39,20 48,13 61,16 70,7 85,9 96,3" },
  { name: "国产芯片中军", change: "+2.15%", note: "温和放量换手", score: 81, signal: "重点盯盘", path: "0,22 9,16 18,18 28,22 39,17 48,16 61,18 70,13 85,14 96,10" },
  { name: "跟风后排情绪股", change: "+7.85%", note: "高开缩量撤单", score: 46, signal: "风控回避", path: "0,7 9,11 18,6 28,8 39,15 48,12 61,15 70,20 85,19 96,25" },
];

export function AuctionScene({ progress }: { progress: number }) {
  const sweep = Math.min(1, progress * 2.1);
  const locked = sweep === 1;
  return (
    <div className="flex min-h-[252px] flex-col">
      <div className="flex items-center justify-between gap-2 pb-3">
        <b className="flex items-center gap-1.5"><ScanLine size={14} />09:25 竞价定格</b>
        <span className="font-mono-num text-[11px] text-gold">启动期 · 仓位上限 50%</span>
      </div>
      <div className="relative flex flex-1 flex-col divide-y divide-hairline border-y border-hairline">
        {candidates.map(({ name, change, note, score, signal, path }, i) => (
          <div key={name} className={`flex flex-1 items-center gap-2 border-l-2 px-2 sm:gap-4 sm:px-3 ${
            i === 0 && locked ? "border-l-optic bg-optic/5" : "border-l-transparent"
          }`}>
            <div className="min-w-0 flex-1">
              <b className="block truncate">{name}</b>
              <span className="mt-1 block text-[11px] text-ink2">{note}</span>
            </div>
            <svg viewBox="0 0 96 30" className="hidden w-[18%] sm:block" aria-hidden>
              <path d="M0 15H96" stroke="var(--line-strong)" strokeDasharray="3 3" />
              <polyline points={path} strokeWidth="1.5" fill="none" stroke={i === 2 ? "var(--down)" : "var(--up)"} />
            </svg>
            <span className="font-mono-num tabular-nums text-[color:color-mix(in_srgb,var(--up)_55%,var(--ink-1))]">{change}</span>
            <b className="font-mono-num w-9 text-right tabular-nums">{i === 0 ? Math.round(score - (1 - sweep) * 6) : score}分</b>
            <span className={`rounded border px-1 py-1 text-[11px] sm:px-2 ${
              locked && i === 0 ? "border-optic bg-optic/15 font-bold text-ink1"
                : locked && i === 2 ? "border-gold/50 text-gold" : "border-hairline text-ink2"
            }`}>{signal}</span>
          </div>
        ))}
        <div
          aria-hidden
          className="absolute inset-x-0 h-px bg-optic motion-reduce:hidden"
          style={{ top: `${100 * sweep}%`, opacity: locked ? 0 : 1 }}
        />
      </div>
      <p className="pt-3 text-[11px] text-ink2">按承接强度排序 · 高开幅度最大，未必是领涨股。</p>
    </div>
  );
}

const verdict = [
  ["立场", "观察主线前排，等待回踩确认"],
  ["触发位", "16.00 元附近放量收回均线"],
  ["失效位", "跌破 15.17 元，撤销原计划"],
  ["反方风险", "板块缩量，跟风股掉队"],
];

export function AdvisorScene({ progress }: { progress: number }) {
  const applied = progress >= 0.4;
  const matched = progress >= 0.67;
  return (
    <div className="flex min-h-[252px] flex-col">
      <header className="flex items-center justify-between gap-1">
        <b className="flex items-center gap-1.5"><Crosshair size={14} />AI 参谋落图 · 成交核对</b>
        <span
          className="rounded border border-gold/40 px-2 py-1 font-semibold text-ink1"
          style={{ backgroundColor: `rgb(var(--gold-rgb) / ${applied ? 0.06 : 0.16 * Math.sin(progress * Math.PI * 5) ** 2})` }}
        >
          落入战术带 →
        </span>
      </header>
      <dl className="my-3 grid flex-1 divide-y divide-hairline border-y border-hairline">
        {verdict.map(([label, text]) => (
          <div key={label} className={`flex items-center border-l-2 px-2 sm:px-4 ${applied ? "border-l-optic" : "border-l-transparent"}`}>
            <dt className="w-[28%] text-ink2">{label}</dt>
            <dd className="font-mono-num tabular-nums">{text}</dd>
          </div>
        ))}
      </dl>
      <div className={`font-mono-num flex items-center justify-center gap-2 rounded border py-2.5 tabular-nums ${
        matched ? "border-optic/50 bg-optic/5 text-ink1" : "border-hairline text-ink2"
      }`}>
        <MapPin size={15} className={matched ? "text-optic" : ""} />
        {matched ? "实盘成交 · 守纪律 · 偏差 +0.2%" : applied ? "已落图 · 等待成交核对" : "等待确认交易计划"}
      </div>
    </div>
  );
}

export function HotmoneyScene({ progress }: { progress: number }) {
  return (
    <div className="flex min-h-[252px] flex-col">
      <header className="flex items-center justify-between pb-3">
        <b>龙虎游资与连板</b>
        <span className="text-ink2">收盘后 · 席位核验</span>
      </header>
      <div className="grid flex-1 divide-y divide-hairline border-y border-hairline">
        {["空间龙头", "主线前排", "低位跟随"].map((label, i) => (
          <div key={label} className={`flex items-center gap-3 border-l-2 px-3 ${i === 0 ? "border-l-up" : "border-l-gold"}`}>
            <b>{4 - i} 连板</b>
            <span className="text-ink2">{label}</span>
            <div className="flex-1 bg-subtle">
              <div className={`h-1 ${i === 0 ? "bg-up" : "bg-gold"}`} style={{ width: `${[12, 38, 88][i] * Math.min(1, progress * 3)}%` }} />
            </div>
            <span className="font-mono-num tabular-nums">{[1, 3, 7][i]} 只</span>
          </div>
        ))}
      </div>
      <div className="mt-3 flex items-center gap-2 rounded border border-hairline p-2.5">
        <ShieldCheck size={15} className="text-gold" />
        <b>席位核验</b>
        <span className="ml-auto text-ink2">机构与游资同向净买入</span>
      </div>
    </div>
  );
}
