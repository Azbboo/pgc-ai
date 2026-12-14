"use client";

import Link from "next/link";
import { ArrowRight, ChartCandlestick, Layers3, NotebookPen, ScanSearch } from "lucide-react";
import { CaliperWidget, LadderWidget, LedgerWidget, UsOptionsGexChartWidget, VerdictWidget } from "./AboutBentoWidgets";
import { RevealBlock, SpotlightCard } from "./AboutMotionPrimitives";

const workflow = [
  ["08:45", "早盘竞价", "先看隔夜消息和主线梯队。09:25 竞价定格，逐只核对高开幅度、量比和封单。"],
  ["09:30", "盘中看盘", "把候选股放上主图，拖出入场带与防守线。盘中按 B 键速记成交，保留当时的判断。"],
  ["盘中随时", "选股策略", "回看相似走势，比较两轨策略的样本外表现，再让参谋列出反方风险。"],
  ["15:00", "盘后复盘", "把成交点与早盘计划逐笔对齐。15:25 策略核验时，分清是选股失误还是执行偏差。"],
];

const systems = [
  {
    Icon: ChartCandlestick, Widget: CaliperWidget, title: "图上三色战术带", accent: "border-t-optic",
    text: "拖动目标、入场和防守价位，60fps 盈亏比卡尺实时算仓。确认股数后，一键挂上双价提醒。",
  },
  {
    Icon: Layers3, Widget: LadderWidget, title: "09:25 竞价矩阵", accent: "border-t-gold",
    text: "从竞价强度追到连板晋级漏斗，辨认前排与跟风，再推演距离异动线还剩多少安全空间。",
  },
  {
    Icon: ScanSearch, Widget: VerdictWidget, title: "AI 参谋四要素裁决", accent: "border-t-gold",
    text: "先读立场、触发位和失效位，再检查反方风险。确认价位后，一键落入主图战术带。",
  },
  {
    Icon: NotebookPen, Widget: LedgerWidget, title: "实盘与模拟双轨账本", accent: "border-t-optic",
    text: "分开记录两套成交。盘后回到不复权日线，核对每一笔成交与原计划，检查执行纪律。",
  },
];

export function AboutSections({ authenticated }: { authenticated: boolean }) {
  return (
    <>
      <section id="workflow" className="scroll-mt-12 border-b border-hairline py-10 sm:py-14">
        <h2 className="text-2xl font-bold tracking-tight">交易日四幕闭环</h2>
        <p className="mt-2 text-sm leading-relaxed text-ink2">
          活体时间轨跟着交易日推进。习惯左侧图标栏，也可以随时切换到经典侧栏。
        </p>
        <ol className="mt-6 grid gap-px overflow-hidden rounded-md border border-hairline bg-[var(--line)] sm:grid-cols-2 lg:grid-cols-4">
          {workflow.map(([time, label, text]) => (
            <li className="bg-panel p-5" key={label}>
              <div className="mb-3 flex items-center justify-between gap-2">
                <h3 className="font-semibold">{label}</h3>
                <span className="font-mono-num text-sm tabular-nums text-gold">{time}</span>
              </div>
              <p className="text-[13px] leading-6 text-ink2">{text}</p>
            </li>
          ))}
        </ol>
      </section>
      <section id="matrix" className="scroll-mt-12 border-b border-hairline py-10 sm:py-14">
        <div className="mb-5 flex items-baseline justify-between gap-2">
          <h2 className="text-2xl font-bold tracking-tight">核心系统矩阵</h2>
          <span className="text-xs text-ink2">以下价位与成交均为示例</span>
        </div>
        <div className="grid gap-3 lg:grid-cols-2">
          {systems.map(({ Icon, Widget, title, accent, text }) => (
            <SpotlightCard key={title} className={`border-t-2 p-4 sm:p-6 ${accent}`}>
              <h3 className="flex items-center gap-2 font-bold"><Icon size={17} />{title}</h3>
              <p className="mb-5 mt-2 text-[13px] leading-6 text-ink2">{text}</p>
              <div className="rounded border border-hairline bg-rail text-xs"><Widget /></div>
            </SpotlightCard>
          ))}
        </div>
      </section>
      <section id="us-options" className="scroll-mt-12 border-b border-hairline py-10 sm:py-14">
        <RevealBlock className="grid items-center gap-8 lg:grid-cols-2 lg:gap-16">
          <div>
            <h2 className="mb-4 text-2xl font-bold tracking-tight">美股期权高阶工作台</h2>
            <p className="text-sm leading-7 text-ink2">
              在 T 型期权链里切换 <abbr title="当日到期合约">0DTE</abbr>、周合约和月合约。
              对照 <abbr title="隐含波动率及其历史区间排名">IV/IVR</abbr>，再用多腿策略沙盘比较不同到期价格下的盈亏。
            </p>
            <p className="mt-4 border-l-2 border-gold pl-3 text-[13px] leading-6">
              点选柱形查看 <abbr title="做市商伽马敞口">GEX</abbr>。零轴上下分别表示正、负敞口，柱越长，敞口越集中。
            </p>
          </div>
          <UsOptionsGexChartWidget />
        </RevealBlock>
      </section>
      <footer className="py-10">
        <div className="flex flex-wrap items-center justify-between gap-5">
          <h2 className="text-xl font-bold">从今天的第一张看盘计划开始</h2>
          <div className="flex gap-2 text-sm font-semibold">
            <Link href="/" className="inline-flex items-center gap-2 rounded bg-optic px-4 py-2.5 text-[var(--control-ink)]">
              进入实盘看盘台 <ArrowRight size={14} />
            </Link>
            <Link href={authenticated ? "/account" : "/login"} className="rounded border border-line-strong px-4 py-2.5 hover:bg-subtle">
              {authenticated ? "个人中心" : "账号登录"}
            </Link>
          </div>
        </div>
        <p className="mt-6 border-t border-hairline pt-5 text-xs leading-6 text-ink2">
          风险提示　页面中的示例、历史回测和参谋研判仅用于展示分析方法，不构成任何投资建议。过往表现不代表未来收益，请独立评估证券与期权交易风险。
        </p>
      </footer>
    </>
  );
}
