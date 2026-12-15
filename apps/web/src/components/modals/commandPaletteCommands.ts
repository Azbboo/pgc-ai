import type { WorkstationView } from "@/types/terminal";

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
    | "skin"
    | "themeMode"
    | "help";
  run: () => void;
}

export function buildCnPaletteCommands(ctx: {
  opticTheme: "midnight" | "daylight" | "oled";
  visualStyle: "precision" | "frosted";
  setMarketMode: (m: "CN_A" | "US") => void;
  setActiveView: (v: WorkstationView) => void;
  setReviewLeftTab: (
    t: "mainline" | "diffusion" | "holdings" | "flow" | "lhb" | "seats" | "noodle"
  ) => void;
  setReviewRightTab: (t: "plan" | "clip" | "auction" | "slots" | "ledger") => void;
  toggleReviewRight: () => void;
  setChartLayoutMode: (m: "single" | "dual" | "quad") => void;
  setShowRiskSandbox: (on: boolean) => void;
  openDrillModal: (opts?: { symbol?: string | null; mode?: "random" | "target" }) => void;
  toggleVisualStyle: () => void;
  toggleOpticTheme: () => void;
  toggleFocusMode: () => void;
  setShortcutsHelpOpen: (open: boolean) => void;
  pushToast: (t: { title: string; tone: "info" | "success" | "warn" | "danger" }) => void;
}): PaletteCommand[] {
  const {
    opticTheme,
    visualStyle,
    setMarketMode,
    setActiveView,
    setReviewLeftTab,
    setReviewRightTab,
    toggleReviewRight,
    setChartLayoutMode,
    setShowRiskSandbox,
    openDrillModal,
    toggleVisualStyle,
    toggleOpticTheme,
    toggleFocusMode,
    setShortcutsHelpOpen,
    pushToast,
  } = ctx;

  return [
    {
      id: "go-watch",
      title: "实盘看盘主屏",
      subtitle: "三栏看盘工作台 · 日周月K线、筹码峰与 AI 副驾驶",
      keywords: "shipan kanpan 实盘 看盘 k线 1",
      shortcut: "1",
      icon: "watch",
      run: () => setActiveView("watch"),
    },
    {
      id: "go-trade", title: "我的交易", subtitle: "成交记录、账户与持仓",
      keywords: "jiaoyi chengjiao 交易 账本 持仓 5", shortcut: "5", icon: "review",
      run: () => setActiveView("trade"),
    },
    {
      id: "go-research", title: "个股研究", subtitle: "查看当前股票的逻辑、证据和跟踪记录",
      keywords: "yanjiu 个股 研究 证据 反证", icon: "watch",
      run: () => setActiveView("research"),
    },
    {
      id: "go-agent",
      title: "AI 精选",
      subtitle: "今日精选、每日简报与交易参谋",
      keywords: "jingxuan jianbao agent 精选 每日简报 参谋 4",
      shortcut: "4",
      icon: "flow",
      run: () => setActiveView("agent"),
    },
    {
      id: "go-intel",
      title: "市场情报",
      subtitle: "催化快讯、选手热议与实盘点评",
      keywords: "qingbao kuaixun intel kol 情报 快讯 催化 选手 热议 博主 0",
      shortcut: "0",
      icon: "intel",
      run: () => setActiveView("intel"),
    },
    {
      id: "open-drill",
      title: "开启「K 线时光机 · 随机妖股盲盒练盘」",
      subtitle: "遮住未来 K 线，严格 A 股 T+1 与一字板限制练短线盘感",
      keywords: "shiguangji lianpan manghe 时光机 练盘 盲盒 模拟 训练 drill",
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
      id: "go-holdings",
      title: "复盘 · 游资持仓金额排名",
      subtitle: "按个股看游资持仓排名 ↔ 按游资看当前持仓股",
      keywords: "chicang youzi paiming 持仓 游资 排名 净持仓",
      icon: "lhb",
      run: () => {
        setActiveView("review");
        setReviewLeftTab("holdings");
      },
    },
    {
      id: "go-flow",
      title: "复盘 · 一图看游资",
      subtitle: "真席位 → 标的核心 → 所属主线三栏资金流向大图",
      keywords: "yitu youzi 一图 看游资 资金流向 席位 图谱",
      icon: "flow",
      run: () => {
        setActiveView("review");
        setReviewLeftTab("flow");
      },
    },
    {
      id: "go-replay",
      title: "强弱回放 · 回放练习",
      subtitle: "沿交易日重看强弱排名、双股走势与研究手记",
      keywords: "huifang qiangruo 回放 轨迹 对照 练习 复盘 9",
      shortcut: "9",
      icon: "review",
      run: () => setActiveView("replay"),
    },
    {
      id: "go-review",
      title: "游资盘后复盘 · 主线与最高标",
      subtitle: "情绪周期坐标、多日真主线拆解与空间龙高度战",
      keywords: "fupan zhuxian 复盘 主线 最高标 情绪周期 6",
      shortcut: "6",
      icon: "review",
      run: () => {
        setActiveView("review");
        setReviewLeftTab("mainline");
      },
    },
    {
      id: "go-lhb",
      title: "复盘 · 龙虎榜席位验真",
      subtitle: "四维辨别高可信真游资、疑似蹭席与混居量化",
      keywords: "longhubang yanzen 龙虎榜 席位 验真 套壳 量化",
      icon: "lhb",
      run: () => {
        setActiveView("review");
        setReviewLeftTab("lhb");
      },
    },
    {
      id: "go-noodle",
      title: "复盘 · 大面避雷雷达",
      subtitle: "今日炸板回撤、跌停核按钮与高位排雷清单",
      keywords: "damian bilei 大面 避雷 炸板 跌停 核按钮",
      icon: "noodle",
      run: () => {
        setActiveView("review");
        setReviewLeftTab("noodle");
      },
    },
    {
      id: "go-plan",
      title: "复盘 · 明日博弈计划与 09:25 竞价锚",
      subtitle: "编辑关注标的池、明日仓位上限与竞价预案",
      keywords: "mingri jihua jingjia 明日 计划 竞价 推演 剪藏",
      icon: "plan",
      run: () => {
        setActiveView("review");
        setReviewRightTab("plan");
        toggleReviewRight();
      },
    },
    {
      id: "go-screener",
      title: "选股入池 · 竞价 / 首板 / 缩量回头草",
      subtitle: "十一套实战选股模型 + 批量入池量化风控评级",
      keywords: "xuangu ruchi shouban huitoucao 选股 入池 首板 回头草 3",
      shortcut: "3",
      icon: "screener",
      run: () => setActiveView("screener"),
    },
    {
      id: "go-theme",
      title: "题材异动雷达",
      subtitle: "板块强度排序、5分钟涨速与日内领涨分时对照",
      keywords: "ticai yidong bankuai 题材 异动 板块 轮动 2",
      shortcut: "2",
      icon: "theme",
      run: () => setActiveView("theme"),
    },
    {
      id: "go-echelon",
      title: "连板梯队与未来十日异动空间",
      subtitle: "今日连板高度分布、近 5 日晋级演化与严重异动推演",
      keywords: "lianban tidui yidong 连板 梯队 晋级 高度 异动 7",
      shortcut: "7",
      icon: "echelon",
      run: () => setActiveView("echelon"),
    },
    {
      id: "go-atlas",
      title: "产业全景 · 20 条硬核产业链与地缘映射",
      subtitle: "2.5D 产业链拆解、地缘事件地图与 5 日领涨成分股",
      keywords: "chanye quanjing atlas 产业 全景 拆解 供应链 8",
      shortcut: "8",
      icon: "theme",
      run: () => setActiveView("atlas"),
    },
    {
      id: "switch-us",
      title: "切换至美股期权工作台",
      subtitle: "独立美股期权 T 型链、GEX 墙位、异动大单与盈亏沙盘",
      keywords: "meigu us options qiquan 美股 期权 gex 0dte 切换",
      icon: "watch",
      run: () => {
        setMarketMode("US");
        setActiveView("us_options");
      },
    },
    {
      id: "toggle-skin",
      title: `切换视觉皮肤：当前「${visualStyle === "precision" ? "光学暗房" : "极简磨砂"}」`,
      subtitle: "在「光学暗房·情绪脉搏」与「极简磨砂·通透呼吸」之间即时对比",
      keywords: "pifu fengge 皮肤 风格 光学 暗房 磨砂 玻璃 对比",
      icon: "skin",
      run: () => {
        toggleVisualStyle();
        const nextName = visualStyle === "precision" ? "极简磨砂 · 通透呼吸" : "光学暗房 · 情绪脉搏";
        pushToast({ title: `已切换视觉皮肤：${nextName}`, tone: "info" });
      },
    },
    {
      id: "toggle-optic",
      title: `切换明暗模式：当前「${opticTheme === "oled" ? "纯黑" : opticTheme === "midnight" ? "深色夜盘" : "浅色日间"}」`,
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
