"use client";

import Link from "next/link";
import {
  ArrowRight,
  Bot,
  ChartCandlestick,
  Compass,
  Filter,
  History,
  Layers3,
  NotebookPen,
  ScanSearch,
} from "lucide-react";
import { CaliperWidget, LadderWidget, LedgerWidget, VerdictWidget } from "./AboutBentoWidgets";
import { RevealBlock, SpotlightCard } from "./AboutMotionPrimitives";

const workbenches = [
  {
    href: "/",
    tag: "主屏看盘",
    title: "实盘看盘",
    Icon: ChartCandlestick,
    text: "单图、双图强弱对比与四宫格联看；叠加三色战术带与盈亏比卡尺、动态可见区间筹码峰与获利盘、神奇九转、区间测距尺、缠论结构与游资足迹。",
  },
  {
    href: "/theme",
    tag: "主线全局",
    title: "市场全景",
    Icon: Compass,
    text: "主线热力与领涨榜单、细分对标与 56 题材早发现潜伏、连板晋级梯队与十日异动推演、2.5D 产业全景图谱一屏直达。",
  },
  {
    href: "/screener",
    tag: "模型选股",
    title: "选股策略",
    Icon: Filter,
    text: "09:25 集合竞价强度矩阵、多维选股雷达，以及 6 套实证策略进化体系与双轨战绩验真，拒绝纸面过拟合。",
  },
  {
    href: "/agent",
    tag: "智能参谋",
    title: "AI 情报室",
    Icon: Bot,
    text: "汇集今日精选、盘前盘后每日简报、实时催化快讯、实盘选手热议与深度多空会诊，输出立场、触发位、失效位与反方风险。",
  },
  {
    href: "/review",
    tag: "收盘归因",
    title: "盘后复盘",
    Icon: History,
    text: "复盘简报梳理情绪周期坐标、策略信号盘后兑现复盘、游资龙虎榜验真与活跃营业部席位胜率榜。",
  },
  {
    href: "/trade",
    tag: "纪律执行",
    title: "计划与账本",
    Icon: NotebookPen,
    text: "今日预案作战台直通盘中执行；实盘与模拟双轨持仓、成交记录支持截图识别导入，自动生成统计复盘与错题归因。",
  },
] as const;

const workflow = [
  ["08:45", "早盘", "查看今日预案与隔夜行业催化，09:25 集合竞价定格后核对高开幅度、量比承接与盘前简报。"],
  ["09:30", "盘中", "实盘看盘多图联看联动市场全景热力，在主图拖出三色战术带、盈亏比卡尺与双价盯盘提醒。"],
  ["选股与 AI", "选股与 AI", "通过选股雷达与 6 套实证策略双轨验真筛选标的，结合 AI 情报室催化快讯与深度多空会诊排雷。"],
  ["15:00", "盘后", "复盘简报与龙虎席位胜率归因，15:25 将实盘与模拟成交逐笔对照早盘原计划，核验执行纪律。"],
] as const;

const systems = [
  {
    Icon: ChartCandlestick, Widget: CaliperWidget, title: "图上三色战术带与筹码结构", accent: "border-t-optic",
    text: "拖动目标、入场和防守价位，盈亏比卡尺实时算仓，配合动态可见区间筹码峰、神奇九转与区间测距尺一键挂上双价提醒。",
  },
  {
    Icon: Layers3, Widget: LadderWidget, title: "09:25 竞价矩阵与连板异动推演", accent: "border-t-gold",
    text: "从竞价承接追到连板晋级漏斗与 56 题材早发现，辨认前排与跟风，再推演距离十日异动线还剩多少安全空间。",
  },
  {
    Icon: ScanSearch, Widget: VerdictWidget, title: "AI 情报室四要素会诊", accent: "border-t-gold",
    text: "先读立场、触发位和失效位，再检查反方风险与催化快讯。确认观察价位后，一键落入主图战术带跟踪。",
  },
  {
    Icon: NotebookPen, Widget: LedgerWidget, title: "今日预案与双轨账本复盘", accent: "border-t-optic",
    text: "实盘与模拟双轨分开记账，支持成交截图识别导入。盘后回到不复权日线，逐笔核对原计划检查执行纪律。",
  },
];

export function AboutSections({ authenticated }: { authenticated: boolean }) {
  return (
    <>
      <section id="workbenches" className="scroll-mt-12 border-b border-hairline py-10 sm:py-14">
        <RevealBlock>
          <div className="mb-6 flex flex-wrap items-baseline justify-between gap-2">
            <div>
              <h2 className="text-2xl font-bold tracking-tight">六大零重叠 A 股工作台</h2>
              <p className="mt-2 text-sm leading-relaxed text-ink2">
                聚焦 A 股全周期实战场景，每个工作台职责清晰、数据同源互通，打开即进入高密度锁屏桌面。
              </p>
            </div>
            <span className="font-mono-num text-xs text-ink2">6 大核心模块 · 顺手直达</span>
          </div>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {workbenches.map(({ href, tag, title, Icon, text }) => (
              <SpotlightCard key={href} className="flex flex-col p-5">
                <div className="flex items-center justify-between gap-2">
                  <span className="inline-flex items-center gap-2 font-bold text-ink1">
                    <Icon size={17} className="text-optic" />
                    {title}
                  </span>
                  <span className="rounded border border-hairline bg-subtle px-2 py-0.5 text-[11px] text-ink2">
                    {tag}
                  </span>
                </div>
                <p className="mt-3 flex-1 text-[13px] leading-6 text-ink2">{text}</p>
                <Link
                  href={href}
                  className="mt-4 inline-flex items-center gap-1 text-xs font-semibold text-optic hover:underline"
                >
                  打开{title} <ArrowRight size={13} />
                </Link>
              </SpotlightCard>
            ))}
          </div>
        </RevealBlock>
      </section>

      <section id="workflow" className="scroll-mt-12 border-b border-hairline py-10 sm:py-14">
        <RevealBlock delay={0.04}>
          <h2 className="text-2xl font-bold tracking-tight">交易日四幕时间轨</h2>
          <p className="mt-2 text-sm leading-relaxed text-ink2">
            顶部四幕时间轨随交易时段推进，从早盘竞价到盘后归因一轨贯通，减少无效切屏与情绪化追涨。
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
        </RevealBlock>
      </section>

      <section id="matrix" className="scroll-mt-12 border-b border-hairline py-10 sm:py-14">
        <RevealBlock delay={0.06}>
          <div className="mb-5 flex items-baseline justify-between gap-2">
            <h2 className="text-2xl font-bold tracking-tight">核心实战能力</h2>
            <span className="text-xs text-ink2">以下价位与成交均为演示样例</span>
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
        </RevealBlock>
      </section>

      <footer className="py-10">
        <div className="flex flex-wrap items-center justify-between gap-5">
          <div>
            <h2 className="text-xl font-bold">从今天的第一张 A 股看盘计划开始</h2>
            <p className="mt-1 text-xs text-ink2">注册即开启自选分组、今日预案、双价提醒与双轨复盘账本。</p>
          </div>
          <div className="flex flex-wrap gap-2 text-sm font-semibold">
            <Link href="/" className="inline-flex items-center gap-2 rounded bg-optic px-4 py-2.5 text-[var(--control-ink)]">
              进入实盘看盘台 <ArrowRight size={14} />
            </Link>
            {authenticated ? (
              <Link href="/account" className="rounded border border-line-strong px-4 py-2.5 hover:bg-subtle">
                个人中心
              </Link>
            ) : (
              <>
                <Link href="/register" className="rounded border border-line-strong px-4 py-2.5 hover:bg-subtle">
                  注册体验
                </Link>
                <Link href="/login" className="rounded border border-hairline px-4 py-2.5 text-ink2 hover:bg-subtle hover:text-ink1">
                  账号登录
                </Link>
              </>
            )}
          </div>
        </div>
        <div className="mt-6 flex flex-wrap items-center justify-between gap-3 border-t border-hairline pt-5 text-xs leading-6 text-ink2">
          <p>
            风险提示　页面中的示例、历史回测和参谋研判仅用于展示分析方法，不构成任何投资建议。过往表现不代表未来收益，请独立评估证券交易风险。
          </p>
          <div className="flex shrink-0 items-center gap-4">
            <Link href="/terms" className="hover:text-optic">服务条款</Link>
            <Link href="/privacy" className="hover:text-optic">隐私说明</Link>
          </div>
        </div>
      </footer>
    </>
  );
}
