"use client";

import { Check } from "lucide-react";

export function CaliperWidget() {
  return (
    <div className="pgc-optic-grid relative overflow-hidden">
      <svg className="absolute inset-0 h-full w-full" viewBox="0 0 320 96" preserveAspectRatio="none" aria-hidden>
        <path d="M0 78L22 74L36 78L52 58L68 66L82 54L94 57L114 34L130 43L151 23L164 26L184 16" stroke="var(--optic)" strokeWidth="1.6" fill="none" />
        <path d="M189 16h9v64h-9M189 54h9" stroke="var(--gold)" strokeWidth="1" fill="none" />
      </svg>
      {[
        ["目标区", "+15.8%", "border-up bg-up/10"],
        ["入场带", "16.00", "border-gold bg-gold/10"],
        ["防守线", "-5.2%", "border-down bg-down/10"],
      ].map(([label, value, color]) => (
        <div key={label} className="flex h-8 items-center justify-end">
          <span className={`font-mono-num flex w-full justify-end gap-2 border-r-2 px-3 py-1 tabular-nums ${color}`}>
            {label}<b className="w-14 text-right">{value}</b>
          </span>
        </div>
      ))}
    </div>
  );
}

export function LadderWidget() {
  return (
    <div className="divide-y divide-hairline">
      {[
        ["三板", "空间龙头", "1", "border-l-up", "bg-up"],
        ["二板", "主线前排", "4", "border-l-gold", "bg-gold"],
        ["首板", "板块助攻", "12", "border-l-optic", "bg-optic"],
      ].map(([tier, label, count, border, bar]) => (
        <div key={tier} className={`flex h-8 items-center gap-4 border-l-2 px-3 ${border}`}>
          <b>{tier}</b><span className="text-ink2">{label}</span>
          <div className="flex-1"><div className={`h-1.5 ${bar}`} style={{ width: `${Number(count) * 8}%` }} /></div>
          <span className="font-mono-num w-10 text-right tabular-nums">{count} 只</span>
        </div>
      ))}
    </div>
  );
}

export function VerdictWidget() {
  return (
    <dl className="grid grid-cols-2">
      {[["立场", "回踩再看"], ["触发", "放量站回 16.00"], ["失效", "跌破 15.17"], ["反方", "板块跟风不足"]].map(([label, value]) => (
        <div className="flex h-12 items-center gap-2 border-hairline px-2 odd:border-r [&:nth-child(-n+2)]:border-b sm:px-4" key={label}>
          <dt className="shrink-0 text-ink2">{label}</dt><dd className="font-mono-num tabular-nums">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

export function LedgerWidget() {
  return (
    <div className="font-mono-num divide-y divide-hairline tabular-nums">
      {[
        ["实盘", "16.03", "+0.2%", "border-l-optic"],
        ["模拟", "16.00", "0.0%", "border-l-gold"],
      ].map(([label, fill, diff, color]) => (
        <div key={label} className={`flex h-12 items-center justify-between border-l-2 px-3 ${color}`}>
          <b>{label}</b><span>成交 {fill}</span><span className="text-ink2">偏差 {diff}</span>
          <span className="flex items-center gap-1"><Check size={13} />守纪律</span>
        </div>
      ))}
    </div>
  );
}
