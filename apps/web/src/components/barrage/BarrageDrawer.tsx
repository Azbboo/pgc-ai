"use client";

import { UsMarketAccessContext } from "@/hooks/usePublicConfig";
import { useContext, useState } from "react";
import { MessageSquareText, SlidersHorizontal, X } from "lucide-react";
import * as Dialog from "@/components/shared/ControlledDialog";
import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { mentionsStock, useBarrageStore, type BarragePreferences } from "@/stores/useBarrageStore";
import { Change, openStock } from "./BarrageParts";
import { BarrageMessage } from "./BarrageMessage";
import { BarrageComposer } from "./BarrageComposer";
import styles from "./Barrage.module.css";

const channels = [["FOLLOW", "跟随市场"], ["CN_A", "A股大厅"], ["US", "美股大厅"], ["ALL", "全站大厅"]] as const;
const modes = [["overlay", "飘屏开"], ["drawer", "仅抽屉"], ["off", "已关闭"]] as const;
const sources = [["ALL", "全部"], ["SIGNAL", "策略信号"], ["TRADER", "交易员"]] as const;
const emptyFeed = { ALL: "暂无相关弹幕", SIGNAL: "暂无策略信号弹幕", TRADER: "暂无交易员弹幕" };
const opacityLevels = [[0.6, "轻柔 60%"], [0.85, "标准 85%"], [0.95, "清晰 100%"]] as const;
const group = "inline-flex items-center rounded-xl bg-subtle p-0.5";

function Controls({ expanded }: { expanded: boolean }) {
  const mode = useBarrageStore((s) => s.mode);
  const lanes = useBarrageStore((s) => s.lanes);
  const opacity = useBarrageStore((s) => s.opacity);
  const canAccessUsMarket = useContext(UsMarketAccessContext);
  const scope = useBarrageStore((s) => s.channelScope);
  const set = useBarrageStore((s) => s.setPreferences);
  return (
    <div className="space-y-2 border-b border-hairline px-3 pb-3">
      <div className="flex flex-wrap items-center justify-between gap-1">
        <div className={group} role="group" aria-label="弹幕模式">
          {modes.map(([value, label]) => (
            <button key={value} type="button" className={styles.pill} aria-pressed={mode === value}
              onClick={() => set({ mode: value })}>{label}</button>
          ))}
        </div>
        <PrecisionSelect<BarragePreferences["channelScope"]> aria-label="弹幕频道" variant="compact"
          value={scope} onChange={(channelScope) => set({ channelScope })}
          options={channels.filter(([channel]) => channel !== "US" || canAccessUsMarket)} />
      </div>
      {expanded && (
        <>
          <div className="flex items-center justify-between text-ink2">
            <span>飘屏轨道<span className="sm:hidden">{lanes === 12 ? "（小屏满屏四轨）" : "（小屏最多两轨）"}</span></span>
            <div className={group + " font-mono-num tabular-nums"}>
              {([[1, "1 轨"], [2, "2 轨"], [3, "3 轨"], [12, "满屏"]] as const).map(([value, label]) => (
                <button key={value} type="button" className={styles.pill} aria-pressed={lanes === value}
                  onClick={() => set({ lanes: value })}>{label}</button>
              ))}
            </div>
          </div>
          <div className="flex flex-wrap items-center justify-between gap-1 text-ink2">
            透明度
            <div className={group + " font-mono-num tabular-nums"}>
              {opacityLevels.map(([value, label]) => (
                <button key={value} type="button" className={styles.pill}
                  aria-pressed={(opacity === 0.8 ? 0.85 : opacity) === value}
                  onClick={() => set({ opacity: value })}>{label}</button>
              ))}
            </div>
          </div>
        </>
      )}
    </div>
  );
}

export function HotSymbols() {
  const canAccessUsMarket = useContext(UsMarketAccessContext);
  const stocks = useBarrageStore((s) => s.hotSymbols);
  const filter = useBarrageStore((s) => s.symbolFilter);
  const select = useBarrageStore((s) => s.setSymbolFilter);
  return (
    <section aria-label="大厅热议" className="shrink-0 border-b border-hairline bg-rail px-3 py-2.5">
      <div className="mb-2 flex items-center justify-between text-[11px] text-ink2">
        <h3 className="text-xs font-semibold text-ink1">大厅热议</h3>
        <span>近 <span className="font-mono-num tabular-nums">30</span> 分钟</span>
      </div>
      {!stocks.length && <p className="text-ink2">暂无热议标的</p>}
      <div className="grid grid-cols-5 gap-1">
        {stocks.slice(0, 5).map((stock, index) => {
          const total = Math.max(1, stock.bull_count + stock.relay_count + stock.bear_count);
          return (
            <button key={stock.symbol} type="button" title={stock.name} aria-label={"仅看" + stock.name}
              aria-pressed={filter?.symbol === stock.symbol} onClick={() => select(stock)}
              className="min-w-0 rounded-lg border border-hairline bg-panel px-1 py-1.5 text-[11px] hover:border-optic/60 aria-pressed:border-optic">
              <span className="flex items-center justify-center gap-1 text-ink2">
                <span className="font-mono-num text-gold tabular-nums">{index + 1}</span>
                <span className="font-mono-num truncate tabular-nums">{stock.mention_count}次</span>
              </span>
              <span className="my-0.5 block truncate font-semibold">{stock.name || stock.symbol}</span>
              <Change value={stock.pct_chg} />
              <span className="mt-1 flex h-0.5 overflow-hidden rounded bg-subtle" aria-hidden="true">
                <span className="bg-up" style={{ width: 100 * (stock.bull_count + stock.relay_count) / total + "%" }} />
                <span className="bg-down" style={{ width: 100 * stock.bear_count / total + "%" }} />
              </span>
            </button>
          );
        })}
      </div>
      {filter && (
        <div className="mt-2 flex items-center gap-2 rounded-lg bg-optic/10 px-2 py-1.5">
          <span className="mr-auto truncate">仅看 {filter.name} 相关弹幕</span>
          <button className="shrink-0 text-optic" onClick={() => openStock(filter, canAccessUsMarket)}>快览</button>
          <button className="shrink-0 text-ink2" onClick={() => select(null)}>清除</button>
        </div>
      )}
    </section>
  );
}

export function SourceControls() {
  const source = useBarrageStore((s) => s.sourceFilter);
  const select = useBarrageStore((s) => s.setSourceFilter);
  const show = useBarrageStore((s) => s.showStrategySignals);
  const set = useBarrageStore((s) => s.setPreferences);
  return (
    <div className="flex shrink-0 items-center justify-between gap-1 border-b border-hairline px-3 py-2">
      <div className={group} role="group" aria-label="消息来源">
        {sources.map(([value, label]) => (
          <button key={value} type="button" className={styles.pill} aria-pressed={source === value}
            onClick={() => select(value)}>{label}</button>
        ))}
      </div>
      <button type="button" role="switch" aria-checked={show} aria-label="策略出股飘屏开关"
        onClick={() => set({ showStrategySignals: !show })}
        className="inline-flex h-8 items-center gap-1.5 whitespace-nowrap rounded-lg px-1 text-ink2 hover:bg-subtle">
        策略出股
        <span aria-hidden="true" className={"flex h-4 w-7 items-center rounded-full p-0.5 " +
          (show ? "bg-optic/20" : "bg-ink2/20")}>
          <span className={"h-3 w-3 rounded-full transition-transform " + (show ? "translate-x-3 bg-optic" : "bg-ink2")} />
        </span>
      </button>
    </div>
  );
}

function Feed() {
  const items = useBarrageStore((s) => s.items);
  const filter = useBarrageStore((s) => s.symbolFilter);
  const error = useBarrageStore((s) => s.feedError);
  const source = useBarrageStore((s) => s.sourceFilter);
  const show = useBarrageStore((s) => s.showStrategySignals);
  const enabled = useBarrageStore((s) => s.strategySignalsEnabled);
  const rows = items.filter((item) => mentionsStock(item, filter?.symbol) &&
    (source !== "ALL" || show || item.stance !== "SIGNAL"));
  return (
    <div role="log" aria-live="off" aria-label="最新弹幕" className="desk-scroll min-h-0 flex-1 overflow-y-auto">
      {source === "SIGNAL" && !enabled && (
        <p role="status" className="bg-subtle px-4 py-2 text-ink2">后台已暂停盘中策略自动播报</p>
      )}
      {error && <p role="status" className="px-4 py-2 text-gold">暂时无法更新弹幕，稍后自动重试</p>}
      {!rows.length && !error && <p className="mt-8 text-center text-ink2">{emptyFeed[source]}</p>}
      {rows.map((item) => <BarrageMessage key={item.message_id} item={item} />)}
    </div>
  );
}

export function BarrageDrawer() {
  const [expanded, setExpanded] = useState(false);
  const off = useBarrageStore((s) => s.mode === "off");
  const open = useBarrageStore((s) => s.drawerOpen);
  const close = useBarrageStore((s) => s.closeDrawer);
  const online = useBarrageStore((s) => s.onlineCount);
  const connected = useBarrageStore((s) => s.connected);
  return (
    <Dialog.Root open={open} onOpenChange={(next) => !next && close()}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-app/40 backdrop-blur-[1px]" />
        <Dialog.Content aria-describedby={undefined} data-barrage-drawer=""
          className={styles.drawer + " fixed inset-y-0 right-0 z-50 flex w-[min(400px,96vw)] flex-col border-l border-line-strong bg-panel text-xs text-ink1 outline-none"}>
          <header className="flex shrink-0 items-center gap-2 px-3 py-3">
            <MessageSquareText size={17} className="text-optic" />
            <Dialog.Title className="text-sm font-semibold">交易大厅弹幕</Dialog.Title>
            <span className={"h-1.5 w-1.5 rounded-full " + (connected ? "bg-statusSuccess" : "bg-ink2/50")} />
            <span className="mr-auto text-[11px] text-ink2">
              {connected ? <><span className="font-mono-num tabular-nums">{online}</span> 人在线</> : off ? "已关闭" : "未连接"}
            </span>
            <button type="button" aria-label="飘屏设置" aria-expanded={expanded} className="desk-button"
              onClick={() => setExpanded(!expanded)}><SlidersHorizontal size={15} /></button>
            <button type="button" data-initial-focus="" aria-label="关闭弹幕抽屉" className="desk-button"
              onClick={close}><X size={17} /></button>
          </header>
          <Controls expanded={expanded} />
          {off ? <p className="my-auto text-center text-ink2">弹幕已关闭，选择飘屏或仅抽屉可重新参与</p> : (
            <>
              <HotSymbols />
              <SourceControls />
              <Feed />
              <BarrageComposer />
            </>
          )}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
