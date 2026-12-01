"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import {
  Clock,
  Columns2,
  Compass,
  Crown,
  Flame,
  GitBranch,
  Grid2x2,
  Keyboard,
  LayoutGrid,
  Maximize2,
  Moon,
  Network,
  Palette,
  Radar,
  Search,
  ShieldAlert,
  Sparkles,
  Star,
  Sun,
  TrendingUp,
  Users,
  X,
} from "lucide-react";
import { api } from "@/lib/api";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import { useAuthRedirect } from "@/hooks/useAuthRedirect";
import { useTerminalStore, useAuthStore } from "@/stores/useTerminalStore";
import type { MarketSearchHit } from "@/types/terminal";

interface PaletteCommand {
  id: string;
  title: string;
  subtitle: string;
  keywords: string;
  shortcut?: string;
  icon: "watch" | "screener" | "theme" | "echelon" | "review" | "flow" | "lhb" | "noodle" | "plan" | "quad" | "dual" | "focus" | "skin" | "themeMode" | "help";
  run: () => void;
}

type FlatRow =
  | { kind: "stock"; key: string; hit: MarketSearchHit }
  | { kind: "recent"; key: string; symbol: string; name?: string }
  | { kind: "cmd"; key: string; cmd: PaletteCommand };

function CommandIcon({ name }: { name: PaletteCommand["icon"] }) {
  const cls = "h-3.5 w-3.5 shrink-0";
  switch (name) {
    case "watch":
      return <TrendingUp className={`${cls} text-optic`} />;
    case "screener":
      return <Sparkles className={`${cls} text-gold`} />;
    case "theme":
      return <Radar className={`${cls} text-up`} />;
    case "echelon":
      return <GitBranch className={`${cls} text-gold`} />;
    case "review":
      return <Crown className={`${cls} text-up`} />;
    case "flow":
      return <Network className={`${cls} text-gold`} />;
    case "lhb":
      return <Users className={`${cls} text-optic`} />;
    case "noodle":
      return <ShieldAlert className={`${cls} text-down`} />;
    case "plan":
      return <Compass className={`${cls} text-up`} />;
    case "quad":
      return <Grid2x2 className={`${cls} text-optic`} />;
    case "dual":
      return <Columns2 className={`${cls} text-gold`} />;
    case "focus":
      return <Maximize2 className={`${cls} text-purpleWarn`} />;
    case "skin":
      return <Palette className={`${cls} text-optic`} />;
    case "themeMode":
      return <Sun className={`${cls} text-gold`} />;
    default:
      return <Keyboard className={`${cls} text-ink2`} />;
  }
}

/**
 * Centered Raycast x Pro-Trader Command Palette (游资键盘精灵):
 * - Triggered by ⌘K / Ctrl+K / / or top bar search trigger
 * - Searches all 5,600+ A-share stocks by code/name/pinyin initials + instant navigation & mode commands
 * - Full keyboard navigation (↑/↓/Enter/Esc) + 1-click Watchlist / Quad Grid actions
 */
export function CommandPaletteModal() {
  const open = useTerminalStore((s) => s.commandPaletteOpen);
  const setOpen = useTerminalStore((s) => s.setCommandPaletteOpen);
  const selectStock = useTerminalStore((s) => s.selectStock);
  const openFullWatch = useTerminalStore((s) => s.openFullWatch);
  const loadIntoQuad = useTerminalStore((s) => s.loadIntoQuad);
  const setActiveView = useTerminalStore((s) => s.setActiveView);
  const setReviewLeftTab = useTerminalStore((s) => s.setReviewLeftTab);
  const setReviewRightTab = useTerminalStore((s) => s.setReviewRightTab);
  const setChartLayoutMode = useTerminalStore((s) => s.setChartLayoutMode);
  const toggleFocusMode = useTerminalStore((s) => s.toggleFocusMode);
  const toggleVisualStyle = useTerminalStore((s) => s.toggleVisualStyle);
  const toggleOpticTheme = useTerminalStore((s) => s.toggleOpticTheme);
  const setShortcutsHelpOpen = useTerminalStore((s) => s.setShortcutsHelpOpen);
  const openDrillModal = useTerminalStore((s) => s.openDrillModal);
  const setShowRiskSandbox = useTerminalStore((s) => s.setShowRiskSandbox);
  const visualStyle = useTerminalStore((s) => s.visualStyle);
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const recentSymbols = useTerminalStore((s) => s.recentSymbols);
  const watchlistItems = useTerminalStore((s) => s.watchlistItems);
  const setWatchlist = useTerminalStore((s) => s.setWatchlist);
  const accessToken = useAuthStore((s) => s.accessToken);
  const pushToast = useTerminalStore((s) => s.pushToast);
  const redirectToLogin = useAuthRedirect();

  const [query, setQuery] = useState("");
  const [hits, setHits] = useState<MarketSearchHit[]>([]);
  const [loading, setLoading] = useState(false);
  const [activeIdx, setActiveIdx] = useState(0);
  const inputRef = useRef<HTMLInputElement | null>(null);

  const commands = useMemo<PaletteCommand[]>(
    () => [
      {
        id: "go-watch",
        title: "实盘看盘主屏",
        subtitle: "三栏看盘工作台 · 分时/日周月K线与 AI 副驾驶",
        keywords: "shipan kanpan 实盘 看盘 k线 分时 1",
        shortcut: "1",
        icon: "watch",
        run: () => setActiveView("watch"),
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
        id: "go-review",
        title: "游资盘后复盘 · 主线与最高标",
        subtitle: "情绪周期坐标、多日真主线拆解与空间龙高度战",
        keywords: "fupan zhuxian 复盘 主线 最高标 情绪周期 5",
        shortcut: "5",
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
        },
      },
      {
        id: "go-screener",
        title: "选股入池 · 放量 / 首板 / 缩量回头草",
        subtitle: "三套实战选股模型 + 批量入池 AI 评级",
        keywords: "xuangu ruchi shouban huitoucao 选股 入池 首板 回头草 2",
        shortcut: "2",
        icon: "screener",
        run: () => setActiveView("screener"),
      },
      {
        id: "go-theme",
        title: "题材异动雷达",
        subtitle: "板块强度排序、5分钟涨速与日内领涨分时对照",
        keywords: "ticai yidong bankuai 题材 异动 板块 轮动 3",
        shortcut: "3",
        icon: "theme",
        run: () => setActiveView("theme"),
      },
      {
        id: "go-echelon",
        title: "连板梯队与资金流向",
        subtitle: "今日连板高度分布与近 5 日晋级演化",
        keywords: "lianban tidui 连板 梯队 晋级 高度 4",
        shortcut: "4",
        icon: "echelon",
        run: () => setActiveView("echelon"),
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
        title: `切换明暗模式：当前「${opticTheme === "midnight" ? "深色夜盘" : "浅色日间"}」`,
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
    ],
    [
      opticTheme,
      openDrillModal,
      pushToast,
      setActiveView,
      setChartLayoutMode,
      setReviewLeftTab,
      setReviewRightTab,
      setShortcutsHelpOpen,
      setShowRiskSandbox,
      toggleFocusMode,
      toggleOpticTheme,
      toggleVisualStyle,
      visualStyle,
    ]
  );

  // Reset search state on open
  useEffect(() => {
    if (!open) return;
    setQuery("");
    setActiveIdx(0);
    const id = window.setTimeout(() => inputRef.current?.focus(), 20);
    return () => window.clearTimeout(id);
  }, [open]);

  // Search full 5,600+ A-share market when open
  useEffect(() => {
    if (!open) return;
    const q = query.trim();
    if (!q) {
      setHits([]);
      setLoading(false);
      return;
    }
    let alive = true;
    setLoading(true);
    const timer = window.setTimeout(() => {
      api
        .marketSearch(q, 10)
        .then((res) => {
          if (alive) setHits(res);
        })
        .catch(() => {
          if (alive) setHits([]);
        })
        .finally(() => {
          if (alive) setLoading(false);
        });
    }, 75);
    return () => {
      alive = false;
      window.clearTimeout(timer);
    };
  }, [open, query]);

  const filteredCommands = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return commands.slice(0, 8);
    return commands.filter(
      (c) =>
        c.title.toLowerCase().includes(q) ||
        c.subtitle.toLowerCase().includes(q) ||
        c.keywords.toLowerCase().includes(q)
    );
  }, [commands, query]);

  const flatRows = useMemo<FlatRow[]>(() => {
    const rows: FlatRow[] = [];
    const q = query.trim();
    if (q) {
      for (const hit of hits) {
        rows.push({ kind: "stock", key: `s-${hit.symbol}`, hit });
      }
      for (const cmd of filteredCommands) {
        rows.push({ kind: "cmd", key: `c-${cmd.id}`, cmd });
      }
    } else {
      for (const r of recentSymbols.slice(0, 5)) {
        rows.push({ kind: "recent", key: `r-${r.symbol}`, symbol: r.symbol, name: r.name });
      }
      for (const cmd of filteredCommands) {
        rows.push({ kind: "cmd", key: `c-${cmd.id}`, cmd });
      }
    }
    return rows;
  }, [filteredCommands, hits, query, recentSymbols]);

  useEffect(() => {
    setActiveIdx(0);
  }, [flatRows.length, query]);

  const executeRow = (row: FlatRow | undefined) => {
    if (!row) return;
    setOpen(false);
    if (row.kind === "stock") {
      selectStock(row.hit.symbol, true);
    } else if (row.kind === "recent") {
      selectStock(row.symbol, true);
    } else {
      row.cmd.run();
    }
  };

  const handleQuickStar = async (e: React.MouseEvent, sym: string, name: string) => {
    e.stopPropagation();
    if (!accessToken) {
      setOpen(false);
      redirectToLogin("登录后可同步和管理你的专属自选股");
      return;
    }
    const inWatch = watchlistItems.some((w) => w.symbol === sym);
    try {
      const res = inWatch
        ? await api.removeWatchlist(accessToken, sym)
        : await api.addWatchlist(accessToken, sym, "主线核心");
      setWatchlist(res.groups, res.items);
      pushToast({
        title: inWatch ? `已移出自选：${name}` : `已加入自选：${name}`,
        tone: "success",
      });
    } catch (err) {
      pushToast({ title: "自选操作失败", description: String(err), tone: "danger" });
    }
  };

  const handleQuickQuad = (e: React.MouseEvent, sym: string, name: string) => {
    e.stopPropagation();
    setOpen(false);
    loadIntoQuad(sym, undefined, true);
    pushToast({ title: `已装入四宫格盯龙：${name}`, tone: "success" });
  };

  return (
    <Dialog.Root open={open} onOpenChange={setOpen}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-black/60 backdrop-blur-sm" />
        <Dialog.Content
          aria-describedby={undefined}
          onKeyDown={(e) => {
            if (e.key === "ArrowDown") {
              e.preventDefault();
              setActiveIdx((i) => (flatRows.length > 0 ? (i + 1) % flatRows.length : 0));
            } else if (e.key === "ArrowUp") {
              e.preventDefault();
              setActiveIdx((i) =>
                flatRows.length > 0 ? (i - 1 + flatRows.length) % flatRows.length : 0
              );
            } else if (e.key === "Enter") {
              e.preventDefault();
              executeRow(flatRows[activeIdx]);
            }
          }}
          className="glass-surface pgc-pop-in fixed left-1/2 top-[11vh] z-50 flex max-h-[76vh] w-[min(640px,94vw)] -translate-x-1/2 flex-col overflow-hidden rounded-2xl border border-line-strong outline-none"
        >
          <Dialog.Title className="sr-only">游资键盘精灵</Dialog.Title>

          {/* Search Input Header */}
          <div className="flex items-center gap-2.5 border-b border-hairline px-4 py-3">
            <Search className="h-4 w-4 shrink-0 text-optic" />
            <input
              ref={inputRef}
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="输入股票代码 / 中文简称 / 拼音（如 600519、gzmt），或输入指令如“一图”“四宫格”“磨砂”..."
              className="w-full bg-transparent text-sm text-ink1 outline-none placeholder:text-ink2/65"
            />
            {query && (
              <button
                type="button"
                onClick={() => setQuery("")}
                className="rounded p-1 text-ink2 hover:bg-subtle hover:text-ink1"
                title="清空输入"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            )}
            <span className="pgc-kbd shrink-0">ESC</span>
          </div>

          {/* Results List */}
          <div className="min-h-0 flex-1 overflow-y-auto px-2 py-2">
            {loading && query.trim() && hits.length === 0 && (
              <div className="py-6 text-center text-xs text-ink2">正在检索全市场 5,600+ A 股...</div>
            )}

            {!loading && flatRows.length === 0 && (
              <div className="py-8 text-center text-xs text-ink2">
                未找到与「{query}」匹配的股票或操盘指令
              </div>
            )}

            {/* Section 1: Stock Matches (when querying) */}
            {query.trim() && hits.length > 0 && (
              <div className="mb-2">
                <div className="flex items-center justify-between px-2.5 py-1 text-[10.5px] font-semibold text-ink2">
                  <span className="flex items-center gap-1">
                    <Flame className="h-3 w-3 text-up" />
                    全市场个股匹配（回车即看）
                  </span>
                  <span>支持代码 / 拼音首字母</span>
                </div>
                <div className="space-y-0.5">
                  {hits.map((hit) => {
                    const rowIdx = flatRows.findIndex((r) => r.key === `s-${hit.symbol}`);
                    const selected = rowIdx === activeIdx;
                    const inWatch = watchlistItems.some((w) => w.symbol === hit.symbol);
                    return (
                      <div
                        key={hit.symbol}
                        onMouseEnter={() => setActiveIdx(rowIdx)}
                        onClick={() => executeRow(flatRows[rowIdx])}
                        className={`flex cursor-pointer items-center justify-between rounded-lg px-2.5 py-2 text-xs transition-colors ${
                          selected
                            ? "bg-optic/15 text-ink1 ring-1 ring-optic/35"
                            : "text-ink1 hover:bg-subtle/80"
                        }`}
                      >
                        <div className="flex min-w-0 items-center gap-2">
                          <span className="font-bold">{hit.name}</span>
                          <span className="font-mono-num text-[11px] text-ink2">{hit.code}</span>
                          {hit.industry && (
                            <span className="truncate rounded bg-subtle px-1.5 py-0.5 text-[10px] text-ink2">
                              {hit.industry}
                            </span>
                          )}
                        </div>
                        <div className="flex shrink-0 items-center gap-2">
                          {hit.price !== null && (
                            <div className="font-mono-num flex items-center gap-1.5 text-[11.5px]">
                              <span className="text-ink1">{fmtPrice(hit.price)}</span>
                              <span
                                className={`min-w-[54px] text-right font-semibold ${
                                  (hit.chg ?? 0) >= 0 ? "text-up" : "text-down"
                                }`}
                              >
                                {fmtPct(hit.chg)}
                              </span>
                            </div>
                          )}
                          <button
                            type="button"
                            onClick={(e) => handleQuickQuad(e, hit.symbol, hit.name)}
                            title="装入四宫格盯龙台"
                            className="rounded p-1 text-ink2 hover:bg-panel hover:text-optic"
                          >
                            <LayoutGrid className="h-3.5 w-3.5" />
                          </button>
                          <button
                            type="button"
                            onClick={(e) => handleQuickStar(e, hit.symbol, hit.name)}
                            title={inWatch ? "移出自选" : "加入自选"}
                            className={`rounded p-1 hover:bg-panel ${
                              inWatch ? "text-gold" : "text-ink2 hover:text-gold"
                            }`}
                          >
                            <Star className={`h-3.5 w-3.5 ${inWatch ? "fill-gold" : ""}`} />
                          </button>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            )}

            {/* Section 2: Recent Viewed Stocks (when empty query) */}
            {!query.trim() && recentSymbols.length > 0 && (
              <div className="mb-2.5">
                <div className="flex items-center justify-between px-2.5 py-1 text-[10.5px] font-semibold text-ink2">
                  <span className="flex items-center gap-1">
                    <Clock className="h-3 w-3 text-optic" />
                    最近看过的股票
                  </span>
                  <span>回车快返</span>
                </div>
                <div className="space-y-0.5">
                  {recentSymbols.slice(0, 5).map((r) => {
                    const rowIdx = flatRows.findIndex((row) => row.key === `r-${r.symbol}`);
                    const selected = rowIdx === activeIdx;
                    const wl = watchlistItems.find((w) => w.symbol === r.symbol);
                    const displayName = r.name || wl?.name || r.symbol.split(".")[0];
                    return (
                      <div
                        key={r.symbol}
                        onMouseEnter={() => setActiveIdx(rowIdx)}
                        onClick={() => executeRow(flatRows[rowIdx])}
                        className={`flex cursor-pointer items-center justify-between rounded-lg px-2.5 py-1.5 text-xs transition-colors ${
                          selected
                            ? "bg-optic/15 text-ink1 ring-1 ring-optic/35"
                            : "text-ink1 hover:bg-subtle/80"
                        }`}
                      >
                        <div className="flex items-center gap-2">
                          <span className="font-semibold">{displayName}</span>
                          <span className="font-mono-num text-[11px] text-ink2">{r.symbol}</span>
                        </div>
                        <div className="flex items-center gap-1.5">
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              setOpen(false);
                              openFullWatch(r.symbol);
                            }}
                            className="rounded border border-hairline bg-subtle px-1.5 py-0.5 text-[10px] text-ink2 hover:border-optic/50 hover:text-optic"
                          >
                            全屏盯盘
                          </button>
                          <button
                            type="button"
                            onClick={(e) => handleQuickQuad(e, r.symbol, displayName)}
                            className="rounded border border-hairline bg-subtle px-1.5 py-0.5 text-[10px] text-ink2 hover:border-gold/50 hover:text-gold"
                          >
                            装四宫格
                          </button>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            )}

            {/* Section 3: Instant Commands */}
            {filteredCommands.length > 0 && (
              <div>
                <div className="px-2.5 py-1 text-[10.5px] font-semibold text-ink2">
                  游资快捷指令与视图直达
                </div>
                <div className="space-y-0.5">
                  {filteredCommands.map((cmd) => {
                    const rowIdx = flatRows.findIndex((row) => row.key === `c-${cmd.id}`);
                    const selected = rowIdx === activeIdx;
                    return (
                      <div
                        key={cmd.id}
                        onMouseEnter={() => setActiveIdx(rowIdx)}
                        onClick={() => executeRow(flatRows[rowIdx])}
                        className={`flex cursor-pointer items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-xs transition-colors ${
                          selected
                            ? "bg-optic/15 text-ink1 ring-1 ring-optic/35"
                            : "text-ink1 hover:bg-subtle/80"
                        }`}
                      >
                        <div className="flex min-w-0 items-center gap-2.5">
                          <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md border border-hairline bg-subtle/90">
                            {cmd.icon === "themeMode" && opticTheme === "daylight" ? (
                              <Moon className="h-3.5 w-3.5 text-optic" />
                            ) : (
                              <CommandIcon name={cmd.icon} />
                            )}
                          </div>
                          <div className="min-w-0">
                            <div className="truncate font-semibold">{cmd.title}</div>
                            <div className="truncate text-[10.5px] text-ink2">{cmd.subtitle}</div>
                          </div>
                        </div>
                        {cmd.shortcut && <span className="pgc-kbd shrink-0">{cmd.shortcut}</span>}
                      </div>
                    );
                  })}
                </div>
              </div>
            )}
          </div>

          {/* Footer Hints */}
          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-hairline bg-subtle/40 px-4 py-2 text-[10.5px] text-ink2">
            <div className="flex items-center gap-3">
              <span className="flex items-center gap-1">
                <span className="pgc-kbd">↑</span>
                <span className="pgc-kbd">↓</span> 移动
              </span>
              <span className="flex items-center gap-1">
                <span className="pgc-kbd">↵</span> 直达
              </span>
              <span className="flex items-center gap-1">
                <span className="pgc-kbd">1-5</span> 切页
              </span>
              <span className="flex items-center gap-1">
                <span className="pgc-kbd">F</span> 专注看图
              </span>
            </div>
            <span className="text-optic/90">PGC 游资键盘精灵</span>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
