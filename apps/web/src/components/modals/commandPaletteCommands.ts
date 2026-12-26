import { getThemeLabel } from "@/lib/themeRegistry";
import type { OpticTheme, WorkstationView } from "@/types/terminal";

export interface PaletteCommand {
  id: string;
  title: string;
  subtitle: string;
  keywords: string;
  shortcut?: string;
  icon:
    | "watch"
    | "screener"
    | "theme"
    | "echelon"
    | "review"
    | "flow"
    | "intel"
    | "lhb"
    | "noodle"
    | "plan"
    | "quad"
    | "dual"
    | "focus"
    | "themeMode"
    | "help";
  run: () => void;
}

export function buildCnPaletteCommands(ctx: {
  opticTheme: OpticTheme;
  navigate: (href: string) => void;
  setActiveView: (v: WorkstationView) => void;
  setChartLayoutMode: (m: "single" | "dual" | "quad") => void;
  setShowRiskSandbox: (on: boolean) => void;
  openDrillModal: (opts?: { symbol?: string | null; mode?: "random" | "target" }) => void;
  toggleOpticTheme: () => void;
  toggleFocusMode: () => void;
  setShortcutsHelpOpen: (open: boolean) => void;
  pushToast: (t: { title: string; tone: "info" | "success" | "warn" | "danger" }) => void;
}): PaletteCommand[] {
  const {
    opticTheme,
    navigate,
    setActiveView,
    setChartLayoutMode,
    setShowRiskSandbox,
    openDrillModal,
    toggleOpticTheme,
    toggleFocusMode,
    setShortcutsHelpOpen,
    pushToast,
  } = ctx;

  return [
    {
      id: "go-watch",
      title: "实盘看盘主屏",
      subtitle: "三栏看盘工作台 · 日周月K线、筹码峰、AI 副驾驶与个股便签",
      keywords: "shipan kanpan 实盘 看盘 k线 1",
      shortcut: "1",
      icon: "watch",
      run: () => setActiveView("watch"),
    },
    {
      id: "go-theme",
      title: "市场全景 · 主线热力与榜单",
      subtitle: "板块强度排序、细分对标与潜伏、连板梯队与产业全景",
      keywords: "shichang quanjing ticai yidong bankuai 市场 全景 题材 异动 板块 轮动 2",
      shortcut: "2",
      icon: "theme",
      run: () => setActiveView("theme"),
    },
    {
      id: "go-screener",
      title: "选股策略 · 09:25 竞价 / 雷达 / 进化",
      subtitle: "实战选股模型 + 竞价矩阵 + 战绩验真与策略进化",
      keywords: "xuangu ruchi shouban huitoucao jingjia 选股 策略 入池 首板 竞价 3",
      shortcut: "3",
      icon: "screener",
      run: () => setActiveView("screener"),
    },
    {
      id: "go-agent",
      title: "AI 情报室 · 今日精选与每日简报",
      subtitle: "今日精选、每日简报、催化快讯、选手热议与 AI 参谋",
      keywords: "jingxuan jianbao agent qingbao 精选 情报 每日简报 参谋 4",
      shortcut: "4",
      icon: "flow",
      run: () => setActiveView("agent"),
    },
    {
      id: "go-trade",
      title: "计划与账本 · 今日预案 / 持仓 / 成交",
      subtitle: "今日预案作战台、实盘/模拟持仓、成交复盘与错题统计",
      keywords: "jiaoyi chengjiao yuan jihua 交易 账本 持仓 预案 计划 5",
      shortcut: "5",
      icon: "review",
      run: () => setActiveView("trade"),
    },
    {
      id: "go-review",
      title: "盘后复盘 · 复盘简报总览",
      subtitle: "情绪周期坐标、多日真主线拆解与空间龙高度战",
      keywords: "fupan zhuxian jianbao 复盘 简报 总览 主线 最高标 情绪周期 6",
      shortcut: "6",
      icon: "review",
      run: () => navigate("/review?tab=overview"),
    },
    {
      id: "go-plan",
      title: "今日预案 · 早盘备选与 09:25 竞价锚",
      subtitle: "盘前秒搜、竞价导入、四维筛选与观察价位",
      keywords: "jinri yuan mingri jihua jingjia 今日 明日 预案 早盘 计划 竞价",
      icon: "plan",
      run: () => navigate("/trade?tab=plan"),
    },
    {
      id: "go-echelon",
      title: "连板梯队与未来十日异动推演",
      subtitle: "晋级漏斗、连板明细、五日晋级矩阵与严重异动空间",
      keywords: "lianban tidui yidong 连板 梯队 晋级 高度 异动",
      icon: "echelon",
      run: () => navigate("/theme?panel=echelon"),
    },
    {
      id: "go-atlas",
      title: "产业全景 · 20 条硬核产业链与地缘映射",
      subtitle: "2.5D 产业链拆解、地缘事件地图与 5 日领涨成分股",
      keywords: "chanye quanjing atlas 产业 全景 拆解 供应链",
      icon: "theme",
      run: () => navigate("/theme?panel=atlas"),
    },
    {
      id: "go-intel",
      title: "催化快讯 · 盘中催化与主线脉络",
      subtitle: "实时催化快讯、行业主线梳理与 AI 核验",
      keywords: "qingbao kuaixun intel cuihua 情报 快讯 催化",
      icon: "intel",
      run: () => navigate("/agent?tab=feed"),
    },
    {
      id: "go-kol",
      title: "选手热议 · 实盘点评与观点追踪",
      subtitle: "活跃实盘选手热议标的与量价反证核对",
      keywords: "xuanshou reyi kol 选手 热议 博主 点评",
      icon: "intel",
      run: () => navigate("/agent?tab=kol"),
    },
    {
      id: "open-drill",
      title: "开启「K 线时光机 · 随机妖股盲盒练盘」",
      subtitle: "遮住未来 K 线，严格 A 股 T+1 与一字板限制练短线盘感",
      keywords: "shiguangji lianpan manghe huifang 时光机 练盘 盲盒 模拟 训练 回放 drill",
      icon: "review",
      run: () => openDrillModal({ mode: "random" }),
    },
    {
      id: "open-sandbox",
      title: "打开「K 线多头盈亏沙盘 & 智能算仓」",
      subtitle: "在主图展开红盈绿亏风险带，反推精准仓位占比与整百股手数",
      keywords: "yingkui shapan suancang 盈亏 沙盘 算仓 手数 仓位 止损",
      icon: "screener",
      run: () => {
        setActiveView("watch");
        setChartLayoutMode("single");
        setShowRiskSandbox(true);
      },
    },
    {
      id: "go-quad",
      title: "开启「四宫格盯龙台」",
      subtitle: "2×2 同屏同步盯龙头、中军、补涨与自选",
      keywords: "sigongge dinglong 四宫格 多图 同屏 盯龙 quad",
      icon: "quad",
      run: () => {
        setActiveView("watch");
        setChartLayoutMode("quad");
        pushToast({ title: "已切换至「四宫格盯龙台」", tone: "info" });
      },
    },
    {
      id: "go-dual",
      title: "开启「双图强弱对比」",
      subtitle: "并排看图 + 分时同轴相对强弱剪刀差曲线",
      keywords: "shuangtu duibi 双图 对比 强弱 叠加 谁先点火",
      icon: "dual",
      run: () => {
        setActiveView("watch");
        setChartLayoutMode("dual");
      },
    },
    {
      id: "go-signals",
      title: "复盘 · 信号复盘",
      subtitle: "盘后核验各策略当日与历史信号兑现与收益分布",
      keywords: "xinhao fupan celue 信号 复盘 策略 兑现 胜率",
      icon: "screener",
      run: () => navigate("/review?tab=signals"),
    },
    {
      id: "go-lhb",
      title: "复盘 · 当日龙虎榜",
      subtitle: "四维辨别高可信真游资、疑似蹭席与混居量化",
      keywords: "longhubang yanzen 龙虎榜 当日 席位 验真 套壳 量化",
      icon: "lhb",
      run: () => navigate("/review?tab=hotmoney&sub=lhb"),
    },
    {
      id: "go-holdings",
      title: "复盘 · 游资持仓榜",
      subtitle: "按个股看游资持仓排名 ↔ 按游资看当前持仓股",
      keywords: "chicang youzi paiming 持仓 游资 排名 净持仓",
      icon: "lhb",
      run: () => navigate("/review?tab=hotmoney&sub=holdings"),
    },
    {
      id: "go-seats",
      title: "复盘 · 席位胜率榜",
      subtitle: "统计活跃游资营业部近阶段上榜胜率与溢价表现",
      keywords: "xiwei shenglv youzi 席位 胜率 营业部 游资 榜单",
      icon: "lhb",
      run: () => navigate("/review?tab=hotmoney&sub=seats"),
    },
    {
      id: "toggle-optic",
      title: `切换明暗模式：当前「${getThemeLabel(opticTheme)}」`,
      subtitle: "深色护眼暗盘 / 明亮浅色日盘一键切换",
      keywords: "shense qianse zhuti 深色 浅色 暗色 亮色 主题",
      icon: "themeMode",
      run: () => toggleOpticTheme(),
    },
    {
      id: "toggle-focus",
      title: "切换「专注看图模式」",
      subtitle: "一键收起左右侧栏，将主图或四宫格放大到全屏",
      keywords: "zhuanzhu quanping 专注 全屏 隐藏侧栏 f",
      shortcut: "F",
      icon: "focus",
      run: () => {
        setActiveView("watch");
        toggleFocusMode();
      },
    },
    {
      id: "open-help",
      title: "查看全部键盘快捷键",
      subtitle: "游资极速操盘快捷键清单与扫票连翻技巧",
      keywords: "kuaijiejian bangzhu 快捷键 帮助 ?",
      shortcut: "?",
      icon: "help",
      run: () => setShortcutsHelpOpen(true),
    },
  ];
}
