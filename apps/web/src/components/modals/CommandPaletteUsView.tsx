"use client";

import { getThemeLabel, isLightTheme } from "@/lib/themeRegistry";
import { composing } from "@/lib/composition";
import { useRouter } from "next/navigation";
import { useDirectory } from "@/components/us/research/useDirectory";
import { accessLabel, stocks } from "@/components/us/research/links";
import { marketStatus, latestQuote } from "@/components/us/usMarketState";
import { useQuoteClock } from "@/components/us/useQuoteClock";
import { useEffect, useMemo, useState } from "react";
import { Activity, BarChart3, Flame, Layers, Moon, Radar, ShieldAlert, Sun } from "lucide-react";
import type { ApiIssuer, ApiUsUniverseSymbolItem } from "@pgc-ai/api-contract";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import { usApi } from "@/lib/usApi";
import { useRealtimeTickStore, useTerminalStore } from "@/stores/useTerminalStore";

interface UsCommand {
  id: string;
  title: string;
  subtitle: string;
  keywords: string;
  shortcut?: string;
  icon: "options" | "flow" | "lab" | "rules" | "cn" | "theme" | "skin";
  run: () => void;
}

type UsFlatRow =
  | { kind: "issuer"; key: string; item: ApiIssuer }
  | { kind: "symbol"; key: string; item: ApiUsUniverseSymbolItem }
  | { kind: "cmd"; key: string; cmd: UsCommand };

export function CommandPaletteUsView({
  open,
  query,
  activeIdx,
  setActiveIdx,
  onClose,
}: {
  open: boolean;
  query: string;
  activeIdx: number;
  setActiveIdx: React.Dispatch<React.SetStateAction<number>>;
  onClose: () => void;
}) {
  const now = useQuoteClock();
  const router = useRouter();
  const matches = useDirectory(query, 0, 12, open && !!query.trim());
  const usUniverse = useTerminalStore((s) => s.usUniverse);
  const setUsUniverse = useTerminalStore((s) => s.setUsUniverse);
  const setUsSelectedSymbol = useTerminalStore((s) => s.setUsSelectedSymbol);
  const setActiveView = useTerminalStore((s) => s.setActiveView);
  const setMarketMode = useTerminalStore((s) => s.setMarketMode);
  const setUsRightTab = useTerminalStore((s) => s.setUsRightTab);
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const toggleOpticTheme = useTerminalStore((s) => s.toggleOpticTheme);
  const toggleVisualStyle = useTerminalStore((s) => s.toggleVisualStyle);
  const usTicks = useRealtimeTickStore((s) => s.usTicks);

  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!open || usUniverse.length > 0) return;
    let alive = true;
    setLoading(true);
    usApi
      .universe()
      .then((items) => {
        if (alive) setUsUniverse(items);
      })
      .catch(() => {})
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [open, usUniverse.length, setUsUniverse]);

  const commands = useMemo<UsCommand[]>(
    () => [
      {
        id: "us-stock",
        title: "美股核心正股",
        subtitle: "查看分时与日周走势",
        keywords: "zhenggu 主图 stocks",
        icon: "options",
        run: () => router.push(stocks("chart")),
      },
      {
        id: "us-directory",
        title: "证券目录",
        subtitle: "检索公司、申报人和可查范围",
        keywords: "mulu directory 公司",
        icon: "options",
        run: () => router.push(stocks("directory")),
      },
      {
        id: "us-financials",
        title: "财报研究",
        subtitle: "原文、定价与前后收盘",
        keywords: "caibao financials earnings",
        icon: "flow",
        run: () => router.push(stocks("financials")),
      },
      {
        id: "us-world",
        title: "全球观察",
        subtitle: "跨市场产业关联与隔夜反应",
        keywords: "quanqiu world 隔夜 映射",
        icon: "flow",
        run: () => router.push(stocks("world")),
      },
      {
        id: "us-studies",
        title: "计划核验",
        subtitle: "记录跨市场判断或核对结果",
        keywords: "jihua studies 计划",
        icon: "rules",
        run: () => router.push(stocks("studies")),
      },
      {
        id: "us-options",
        title: "美股期权综合看盘",
        subtitle: "标的 K 线叠加 GEX 墙位、Max Pain 与 0DTE T 型期权链",
        keywords: "qiquan options gex tchain 美股 期权 1",
        shortcut: "1",
        icon: "options",
        run: () => setActiveView("us_options"),
      },
      {
        id: "us-flow",
        title: "美股期权异动雷达",
        subtitle: "扫描大额权利金扫单与 Vol>OI 机构异动流向",
        keywords: "yidong leida flow sweep 异动 雷达 大单 2",
        shortcut: "2",
        icon: "flow",
        run: () => setActiveView("us_flow"),
      },
      {
        id: "us-lab",
        title: "美股期权策略沙盘",
        subtitle: "多腿组合到期盈亏、T+N 曲线与 Greeks 推演",
        keywords: "shapan celue lab greeks 沙盘 策略 盈亏 3",
        shortcut: "3",
        icon: "lab",
        run: () => setActiveView("us_lab"),
      },
      {
        id: "us-rules",
        title: "期权价格与 GEX 盯盘规则",
        subtitle: "设置合约价、IV 异动及伽马墙触及告警",
        keywords: "guize dingpan rules alert 规则 告警 盯盘",
        icon: "rules",
        run: () => {
          setActiveView("us_options");
          setUsRightTab("rules");
        },
      },
      {
        id: "switch-cn",
        title: "切换回 A 股实盘工作台",
        subtitle: "返回 A 股七视图全景看盘与游资复盘",
        keywords: "agu cn china 切换 A股 返回",
        icon: "cn",
        run: () => {
          setMarketMode("CN_A");
          setActiveView("watch");
        },
      },
      {
        id: "us-theme",
        title: `切换明暗模式：当前「${getThemeLabel(opticTheme)}」`,
        subtitle: "深色护眼暗盘 / 明亮浅色日盘一键切换",
        keywords: "shense qianse theme 深色 浅色 主题",
        icon: "theme",
        run: () => toggleOpticTheme(),
      },
      {
        id: "us-skin",
        title: "切换视觉皮肤（光学暗房 / 极简磨砂）",
        subtitle: "即时对比两套工作台视觉风格",
        keywords: "skin pifu 皮肤 磨砂 暗房",
        icon: "skin",
        run: () => toggleVisualStyle(),
      },
    ],
    [router, opticTheme, setActiveView, setMarketMode, setUsRightTab, toggleOpticTheme, toggleVisualStyle]
  );

  const matchedSymbols = useMemo(() => {
    const enabled = usUniverse.filter((u) => u.enabled !== false);
    const q = query.trim().toLowerCase();
    if (!q) return enabled.slice(0, 8);
    return enabled
      .filter(
        (u) =>
          u.symbol.toLowerCase().includes(q) ||
          u.name_cn.toLowerCase().includes(q) ||
          (u.sector || "").toLowerCase().includes(q)
      )
      .slice(0, 12);
  }, [usUniverse, query]);

  const filteredCommands = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return commands;
    return commands.filter(
      (c) =>
        c.title.toLowerCase().includes(q) ||
        c.subtitle.toLowerCase().includes(q) ||
        c.keywords.toLowerCase().includes(q)
    );
  }, [commands, query]);

  const issuers = useMemo(
    () => (matches.data?.rows ?? []).filter((i) => !matchedSymbols.some((s) => s.symbol === i.symbol)),
    [matchedSymbols, matches.data]
  );
  const flatRows = useMemo<UsFlatRow[]>(() => {
    const out: UsFlatRow[] = [];
    for (const item of matchedSymbols) out.push({ kind: "symbol", key: `u-${item.symbol}`, item });
    for (const item of issuers) out.push({ kind: "issuer", key: "i-" + item.symbol, item });
    for (const cmd of filteredCommands) out.push({ kind: "cmd", key: `c-${cmd.id}`, cmd });
    return out;
  }, [matchedSymbols, filteredCommands, issuers]);

  useEffect(() => {
    setActiveIdx(0);
  }, [flatRows.length, query, setActiveIdx]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (composing(e) || !(e.target instanceof HTMLInputElement)) return;
      if (e.key === "ArrowDown") {
        e.preventDefault();
        setActiveIdx((i) => (flatRows.length > 0 ? (i + 1) % flatRows.length : 0));
      } else if (e.key === "ArrowUp") {
        e.preventDefault();
        setActiveIdx((i) => (flatRows.length > 0 ? (i - 1 + flatRows.length) % flatRows.length : 0));
      } else if (e.key === "Enter") {
        const row = flatRows[activeIdx];
        if (!row) return;
        e.preventDefault();
        onClose();
        if (row.kind === "symbol") {
          setUsSelectedSymbol(row.item.symbol);
          setActiveView("us_options");
        } else if (row.kind === "issuer") {
          router.push(stocks("directory", row.item.symbol));
        } else {
          row.cmd.run();
        }
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [router, open, flatRows, activeIdx, setActiveIdx, onClose, setUsSelectedSymbol, setActiveView]);

  useEffect(() => {
    document.querySelector('#palette-results [aria-selected="true"]')?.scrollIntoView({ block: "nearest" });
  }, [activeIdx, flatRows]);

  const renderCmdIcon = (icon: UsCommand["icon"]) => {
    const cls = "h-3.5 w-3.5 shrink-0";
    if (icon === "options") return <BarChart3 className={`${cls} text-optic`} />;
    if (icon === "flow") return <Radar className={`${cls} text-up`} />;
    if (icon === "lab") return <Activity className={`${cls} text-gold`} />;
    if (icon === "rules") return <ShieldAlert className={`${cls} text-purpleWarn`} />;
    if (icon === "skin") return <Layers className={`${cls} text-optic`} />;
    if (icon === "theme") {
      return isLightTheme(opticTheme) ? (
        <Moon className={`${cls} text-optic`} />
      ) : (
        <Sun className={`${cls} text-gold`} />
      );
    }
    return <Flame className={`${cls} text-up`} />;
  };

  return (
    <div
      id="palette-results"
      role="listbox"
      aria-label="美股搜索结果"
      className="desk-scroll min-h-0 flex-1 overflow-y-auto p-2"
    >
      {loading && matchedSymbols.length === 0 && (
        <div className="py-6 text-center text-xs text-ink2">正在加载美股核心精锐池...</div>
      )}

      {!loading && flatRows.length === 0 && (
        <div className="py-8 text-center text-xs text-ink2">
          {matches.waiting
            ? "正在查证券目录…"
            : matches.isError
              ? "目录暂时不可用，可稍后重试。"
              : "没有匹配的标的或指令"}
        </div>
      )}

      {matchedSymbols.length > 0 && (
        <div className="mb-2">
          <div className="flex items-center justify-between px-2.5 py-1 text-[10.5px] font-semibold text-ink2">
            <span>美股核心精锐池标的（回车切换期权链）</span>
            <span>支持代码 / 中文名称 / 板块</span>
          </div>
          <div className="space-y-0.5">
            {matchedSymbols.map((item) => {
              const rowIdx = flatRows.findIndex((r) => r.key === `u-${item.symbol}`);
              const selected = rowIdx === activeIdx;
              const tick = latestQuote(item.symbol, undefined, usTicks[item.symbol.toUpperCase()], now).price;
              return (
                <div
                  key={item.symbol}
                  role="option"
                  aria-selected={selected}
                  onMouseMove={() => setActiveIdx(rowIdx)}
                  onClick={() => {
                    onClose();
                    setUsSelectedSymbol(item.symbol);
                    setActiveView("us_options");
                  }}
                  className={`flex cursor-pointer items-center justify-between rounded-lg px-2.5 py-2 text-xs transition-colors ${
                    selected ? "bg-optic/15 text-ink1 ring-1 ring-optic/35" : "text-ink1 hover:bg-subtle/80"
                  }`}
                >
                  <div className="flex min-w-0 items-center gap-2">
                    <span className="font-mono-num font-bold text-optic">{item.symbol}</span>
                    <span className="font-semibold">{item.name_cn}</span>
                    {item.sector && (
                      <span className="truncate rounded bg-subtle px-1.5 py-0.5 text-[10px] text-ink2">
                        {item.sector}
                      </span>
                    )}
                  </div>
                  {tick && (
                    <div className="font-mono-num flex items-center gap-1.5 text-[11px]">
                      <span className="text-ink2">{marketStatus(tick)}</span>
                      <span>${fmtPrice(tick.price)}</span>
                      <span className={(tick.pct_chg ?? 0) >= 0 ? "text-up" : "text-down"}>
                        {fmtPct(tick.pct_chg)}
                      </span>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      )}

      {issuers.length > 0 && (
        <div className="mb-2">
          <div className="px-2.5 py-1 text-[11px] text-ink2">证券目录 · 回车查看资料</div>
          {issuers.map((item) => {
            const index = flatRows.findIndex((r) => r.key === "i-" + item.symbol);
            return (
              <button
                key={item.symbol}
                role="option"
                aria-selected={activeIdx === index}
                onMouseMove={() => setActiveIdx(index)}
                className="flex w-full items-center gap-3 rounded-lg p-2 text-left text-xs aria-selected:bg-optic/15"
                onClick={() => {
                  onClose();
                  router.push(stocks("directory", item.symbol));
                }}
              >
                <b className="font-mono-num text-optic">{item.symbol}</b>
                <span className="flex-1 truncate">{item.name_cn || item.name}</span>
                <span className="text-ink2">{accessLabel[item.access]}</span>
              </button>
            );
          })}
        </div>
      )}
      {filteredCommands.length > 0 && (
        <div>
          <div className="px-2.5 py-1 text-[10.5px] font-semibold text-ink2">美股快捷指令与视图直达</div>
          <div className="space-y-0.5">
            {filteredCommands.map((cmd) => {
              const rowIdx = flatRows.findIndex((r) => r.key === `c-${cmd.id}`);
              const selected = rowIdx === activeIdx;
              return (
                <div
                  key={cmd.id}
                  role="option"
                  aria-selected={selected}
                  onMouseMove={() => setActiveIdx(rowIdx)}
                  onClick={() => {
                    onClose();
                    cmd.run();
                  }}
                  className={`flex cursor-pointer items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-xs transition-colors ${
                    selected ? "bg-optic/15 text-ink1 ring-1 ring-optic/35" : "text-ink1 hover:bg-subtle/80"
                  }`}
                >
                  <div className="flex min-w-0 items-center gap-2.5">
                    <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md border border-hairline bg-subtle/90">
                      {renderCmdIcon(cmd.icon)}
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
  );
}
