"use client";

import Link from "next/link";
import {
  Activity,
  ArrowRight,
  BellRing,
  Flame,
  Globe2,
  Layers,
  LineChart,
  Scale,
  ShieldCheck,
  Sparkles,
  Users,
} from "lucide-react";

const TRADING_DAY_STEPS = [
  {
    time: "08:45",
    phase: "盘前定调",
    title: "情绪水位与主线催化",
    desc: "汇总隔夜主线催化、板块梯队与情绪周期水位，先定仓位上限与防守基调，拒绝盲目开仓。",
    href: "/agent",
    linkLabel: "看情报作战室",
    tone: "text-optic border-optic/40 bg-optic/10",
  },
  {
    time: "09:25",
    phase: "竞价定格",
    title: "封单变化与 4 大竞价战法",
    desc: "追踪 09:20 至 09:25 真实封单增减与撤单信号，按开盘可买价口径打分排雷，锁定温和强承接前排。",
    href: "/screener",
    linkLabel: "看竞价与选股",
    tone: "text-up border-up/40 bg-up/10",
  },
  {
    time: "09:30–15:00",
    phase: "盘中执行",
    title: "60 秒量比归一与结构防守",
    desc: "三栏锁屏看盘叠加筹码峰与均线带，盘中按 240 分钟交易时钟实时归一化量比与到价盯盘，严守止损红线。",
    href: "/",
    linkLabel: "进实盘看盘台",
    tone: "text-gold border-gold/40 bg-gold/10",
  },
  {
    time: "15:25",
    phase: "复盘进化",
    title: "账本验真与影子提案归因",
    desc: "收盘后按真实行情自动结算次日胜率与避坑率，沉淀错题记忆卡，并仅生成影子优化提案交由人工审批。",
    href: "/review",
    linkLabel: "看盘后复盘",
    tone: "text-down border-down/40 bg-down/10",
  },
] as const;

const CORE_CAPABILITIES = [
  {
    icon: LineChart,
    tone: "text-optic",
    tag: "主屏工作台",
    title: "三栏锁屏实盘看盘与筹码峰",
    desc: "5,600+ A股代码/拼音秒搜，日周月多周期走势叠加筹码密集峰、情绪脉搏与 60 秒盘中量比/到价实时提醒。",
    href: "/",
  },
  {
    icon: Flame,
    tone: "text-up",
    tag: "选股赛马",
    title: "11 套策略赛马与多日防守回测",
    desc: "覆盖早盘竞价、盘中打板与缩量回踩三大场景，趋势类策略接入分批止盈 + 收盘结构防守，拒绝单一暴利幻觉。",
    href: "/screener",
  },
  {
    icon: ShieldCheck,
    tone: "text-gold",
    tag: "买点纪律",
    title: "研选作战池三重门控状态机",
    desc: "大盘多头、20 日趋势线与主线题材资金三重校验，完整跟踪「观察 → 触发 → 持仓防守 → 了结/淘汰」并一键挂止损预警。",
    href: "/screener",
  },
  {
    icon: Layers,
    tone: "text-purpleWarn",
    tag: "风控标尺",
    title: "连板梯队与未来十日异动空间",
    desc: "一屏掌握连板晋级脉络与板块资金流向，提前推演 10 日/30 日严重异动红线、次日压异动上限价与滚出释放窗口。",
    href: "/echelon",
  },
  {
    icon: Users,
    tone: "text-up",
    tag: "对手盘洞察",
    title: "新生代游资持仓与选手热议榜",
    desc: "统一归并主流一线与新生代游资席位，追踪 10/30/60 日胜率与在场持仓金额，同步聚合全网实盘选手热议共识。",
    href: "/review",
  },
  {
    icon: Scale,
    tone: "text-optic",
    tag: "智能副驾驶",
    title: "交易参谋双视角与调参审批",
    desc: "多头进攻与冷血风控双视角对辩，给出明确触发价与失效条件；所有作战计划与规则提案均支持行内调参后人工审批写回。",
    href: "/agent",
  },
] as const;

const US_HIGHLIGHTS = [
  {
    term: "0DTE / 周月 T 型链",
    desc: "覆盖核心高流动性美股标的，快速看清 Call/Put（看涨/看跌）隐含波动率 IV 与未平仓分布 OI。",
  },
  {
    term: "GEX 墙位与 Max Pain",
    desc: "直接在标的走势上叠加做市商 Gamma 敞口支撑/压制墙位与最大痛点参考，辅助判断盘中波动边界。",
  },
  {
    term: "多腿盈亏沙盘",
    desc: "支持价差与跨式组合盈亏曲线推演、希腊字母（Delta/Gamma/Theta/Vega）净敞口校验与独立持仓账本。",
  },
] as const;

export function AboutSections({ authenticated }: { authenticated: boolean }) {
  return (
    <>
      {/* Section 3: Full Trading Day Closed-Loop Timeline */}
      <section id="workflow" className="border-t border-hairline bg-rail/55 py-14 sm:py-18">
        <div className="mx-auto max-w-[1160px] px-5 sm:px-8">
          <div className="max-w-[680px]">
            <div className="font-mono-num text-[11px] font-semibold tracking-wider text-optic">
              完整交易日节拍 · 从定调到复盘
            </div>
            <h2 className="mt-2 text-2xl font-extrabold tracking-tight text-ink1 sm:text-[28px]">
              围绕一个真实交易日运转，而不是堆砌零散指标
            </h2>
            <p className="mt-2 text-sm leading-relaxed text-ink2">
              短线盈亏往往取决于纪律是否连贯。PGC看盘把盘前定调、09:25 竞价、盘中盯盘与盘后账本验真串成一条闭环，让每一次出手都可追溯、可复盘。
            </p>
          </div>

          <div className="mt-8 grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-4">
            {TRADING_DAY_STEPS.map((step) => (
              <div
                key={step.time}
                className="panel-card flex flex-col justify-between p-4 sm:p-5"
              >
                <div>
                  <div className="flex items-center justify-between gap-2">
                    <span className={`font-mono-num rounded border px-2 py-0.5 text-[11px] font-bold ${step.tone}`}>
                      {step.time}
                    </span>
                    <span className="text-[11px] font-semibold text-ink2">{step.phase}</span>
                  </div>
                  <h3 className="mt-3 text-[15px] font-bold text-ink1">{step.title}</h3>
                  <p className="mt-2 text-xs leading-relaxed text-ink2">{step.desc}</p>
                </div>

                <Link
                  href={step.href}
                  className="mt-4 inline-flex items-center gap-1 text-xs font-semibold text-optic hover:underline"
                >
                  <span>{step.linkLabel}</span>
                  <ArrowRight className="h-3.5 w-3.5" />
                </Link>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* Section 4: 6-Engine Bento Capabilities Matrix */}
      <section id="matrix" className="border-t border-hairline py-14 sm:py-18">
        <div className="mx-auto max-w-[1160px] px-5 sm:px-8">
          <div className="flex flex-wrap items-end justify-between gap-4">
            <div className="max-w-[680px]">
              <div className="font-mono-num text-[11px] font-semibold tracking-wider text-up">
                核心实战矩阵 · A股主线全覆盖
              </div>
              <h2 className="mt-2 text-2xl font-extrabold tracking-tight text-ink1 sm:text-[28px]">
                六大实战引擎协同，把看盘、选股、风控与复盘合而为一
              </h2>
            </div>
            <Link
              href="/screener"
              className="inline-flex items-center gap-1.5 rounded-lg border border-hairline bg-panel px-3 py-1.5 text-xs font-semibold text-ink1 transition-colors hover:border-optic/60 hover:text-optic"
            >
              <span>直接体验选股与作战池</span>
              <ArrowRight className="h-3.5 w-3.5" />
            </Link>
          </div>

          <div className="mt-8 grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
            {CORE_CAPABILITIES.map((cap) => {
              const Icon = cap.icon;
              return (
                <Link
                  key={cap.title}
                  href={cap.href}
                  className="panel-card group flex flex-col justify-between p-5 transition-all hover:border-optic/45"
                >
                  <div>
                    <div className="flex items-center justify-between gap-2">
                      <span className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-hairline bg-subtle/80">
                        <Icon className={`h-4 w-4 ${cap.tone}`} />
                      </span>
                      <span className="rounded bg-subtle px-2 py-0.5 text-[10.5px] font-medium text-ink2">
                        {cap.tag}
                      </span>
                    </div>
                    <h3 className="mt-3.5 text-[15px] font-bold text-ink1 transition-colors group-hover:text-optic">
                      {cap.title}
                    </h3>
                    <p className="mt-2 text-xs leading-relaxed text-ink2">{cap.desc}</p>
                  </div>
                  <div className="mt-4 inline-flex items-center gap-1 text-[11.5px] font-semibold text-ink2 transition-colors group-hover:text-optic">
                    <span>打开对应工作台</span>
                    <ArrowRight className="h-3 w-3" />
                  </div>
                </Link>
              );
            })}
          </div>
        </div>
      </section>

      {/* Section 5: Advanced Multi-Market Expansion — US Options */}
      <section id="us-options" className="border-t border-hairline bg-rail/55 py-14 sm:py-16">
        <div className="mx-auto max-w-[1160px] px-5 sm:px-8">
          <div className="panel-card overflow-hidden p-6 sm:p-8">
            <div className="flex flex-wrap items-start justify-between gap-4 border-b border-hairline pb-5">
              <div className="max-w-[660px]">
                <div className="inline-flex items-center gap-1.5 rounded-full border border-optic/40 bg-optic/10 px-2.5 py-0.5 text-[11px] font-semibold text-optic">
                  <Globe2 className="h-3.5 w-3.5" />
                  <span>高阶多市场拓展 · 独立通道与视图隔离</span>
                </div>
                <h2 className="mt-3 text-xl font-extrabold tracking-tight text-ink1 sm:text-2xl">
                  美股期权工作台：一键切换，兼顾跨市场结构机会
                </h2>
                <p className="mt-1.5 text-xs leading-relaxed text-ink2 sm:text-[13px]">
                  除 A 股主战场外，顶部市场胶囊支持一键切入独立美股期权工作台，聚焦高流动性核心标的，提供中文主界面与通用期权专业简称对照。
                </p>
              </div>
              <Link
                href="/us/options"
                className="inline-flex items-center gap-1.5 rounded-lg border border-optic/50 bg-optic/10 px-3.5 py-2 text-xs font-semibold text-optic transition-colors hover:bg-optic hover:text-slate-950"
              >
                <span>预览美股期权台</span>
                <ArrowRight className="h-3.5 w-3.5" />
              </Link>
            </div>

            <div className="mt-5 grid grid-cols-1 gap-4 md:grid-cols-3">
              {US_HIGHLIGHTS.map((item) => (
                <div
                  key={item.term}
                  className="rounded-lg border border-hairline bg-subtle/45 p-4"
                >
                  <div className="font-mono-num text-xs font-bold text-ink1">{item.term}</div>
                  <p className="mt-1.5 text-xs leading-relaxed text-ink2">{item.desc}</p>
                </div>
              ))}
            </div>
          </div>
        </div>
      </section>

      {/* Section 6: Bottom CTA + Restrained Risk Disclaimer */}
      <section className="border-t border-hairline py-14 sm:py-16">
        <div className="mx-auto max-w-[1160px] px-5 sm:px-8">
          <div className="mood-banner-surface panel-card flex flex-col items-start justify-between gap-6 p-6 sm:flex-row sm:items-center sm:p-8">
            <div className="max-w-[620px] space-y-2">
              <div className="inline-flex items-center gap-1.5 text-xs font-semibold text-gold">
                <BellRing className="h-3.5 w-3.5" />
                <span>登录后解锁个人专属同步空间</span>
              </div>
              <h2 className="text-xl font-extrabold tracking-tight text-ink1 sm:text-2xl">
                准备好把每一笔交易纳入清晰纪律了吗？
              </h2>
              <p className="text-xs leading-relaxed text-ink2 sm:text-[13px]">
                未登录即可直接以游客身份浏览全市场行情、选股雷达与盘后复盘；登录或受邀注册后，个人自选分组、到价/量比盯盘规则、研选作战池与交易参谋错题记忆将自动随账号加密同步。
              </p>
            </div>

            <div className="flex shrink-0 flex-wrap items-center gap-2.5">
              <Link
                href="/"
                className="inline-flex h-10 items-center gap-1.5 rounded-lg bg-optic px-4 text-xs font-bold text-slate-950 transition-all hover:brightness-105"
              >
                <Activity className="h-4 w-4" />
                <span>进入实盘看盘</span>
              </Link>
              {authenticated ? (
                <Link
                  href="/account"
                  className="inline-flex h-10 items-center gap-1.5 rounded-lg border border-line-strong bg-panel px-4 text-xs font-semibold text-ink1 transition-colors hover:border-optic/60 hover:text-optic"
                >
                  <Sparkles className="h-4 w-4 text-optic" />
                  <span>打开个人中心</span>
                </Link>
              ) : (
                <Link
                  href="/login"
                  className="inline-flex h-10 items-center gap-1.5 rounded-lg border border-line-strong bg-panel px-4 text-xs font-semibold text-ink1 transition-colors hover:border-optic/60 hover:text-optic"
                >
                  <span>账号登录 / 邀请注册</span>
                  <ArrowRight className="h-3.5 w-3.5" />
                </Link>
              )}
            </div>
          </div>

          <footer className="mt-8 flex flex-col justify-between gap-3 border-t border-hairline/70 pt-5 text-[11px] leading-relaxed text-ink2 sm:flex-row sm:items-center">
            <p className="max-w-[780px]">
              风险与合规提示：PGC看盘为量化行情分析、策略验真与交易纪律辅助终端，页面所涉历史回测、示范视图与参谋研判均不构成任何投资建议，亦不承诺任何收益。证券与期权交易具有较高波动风险，请结合自身风险承受能力独立决策。
            </p>
            <div className="font-mono-num shrink-0 text-ink2/80">
              PGC · 永赚资本
            </div>
          </footer>
        </div>
      </section>
    </>
  );
}
