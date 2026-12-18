"use client";

import { isLightTheme } from "@/lib/themeRegistry";
import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import * as Dialog from "@radix-ui/react-dialog";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { UsMarketAccessContext } from "@/hooks/usePublicConfig";
import { useContext, useState } from "react";
import {
  ArrowLeft,
  CandlestickChart,
  GitCompareArrows,
  History,
  Maximize2,
  Minimize2,
  Moon,
  MousePointer2,
  Rows3,
  Search,
  Sun,
  Timer,
  Waypoints,
  X,
} from "lucide-react";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { PgcBrandMark } from "@/components/shared/PgcBrandMark";
import { ReplaySurface } from "./graphics/ReplaySurface";
import { ReplayJournal } from "./journal/ReplayJournal";
import { JournalButton } from "./journal/JournalButton";
import { ObservationPool, PoolEditor } from "./ObservationPool";
import { ReplayTimeline } from "./ReplayTimeline";
import { parseReplay, replayHref, type ReplayWindow, type ReplayStock } from "./model";
import { useReplay, type ReplayControls } from "./useReplay";
import { loadReplay, type ReplayEntry } from "./loadReplay";

const views = [
  ["rank", "强弱轨迹", Waypoints],
  ["stock", "个股看盘", CandlestickChart],
  ["duo", "双股对照", GitCompareArrows],
] as const;

export function ReplayWorkspace() {
  const params = useSearchParams();
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const entry = parseReplay(new URLSearchParams(params.toString()));
  const query = useQuery({
    queryKey: [
      "replay",
      owner ?? null,
      entry?.pool,
      entry?.pool.length ? "" : entry?.focus,
      entry?.day,
      entry?.cutoff,
    ],
    enabled: entry !== null,
    queryFn: ({ signal }) => loadReplay(entry!, signal),
    staleTime: 60000,
    retry: 1,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  });
  const [version, setVersion] = useState(0);
  const router = useRouter();
  function open(href: string) {
    if (href === window.location.pathname + window.location.search) setVersion((n) => n + 1);
    else router.replace(href, { scroll: false });
  }
  const data = query.data;
  const missing = !data?.stocks.length || !data.dates.length;
  const absentDay = entry?.day && data && !data.dates.includes(entry.day);
  if (!entry || missing || absentDay) {
    const message = !entry
      ? "观察池代码或日期不正确"
      : query.isError
        ? "暂时无法读取历史收盘数据"
        : query.isPending
          ? "正在对齐交易日…"
          : absentDay
            ? entry.day + " 没有收盘记录"
            : "暂时没有可回放的日线";
    return (
      <div className="rp-empty" role="status">
        <PgcBrandMark size={48} />
        <h1>{message}</h1>
        <div>
          <Link href="/">返回看盘</Link>
          {entry && !query.isPending && <button onClick={() => void query.refetch()}>重新读取</button>}
          {params.size > 0 && <button onClick={() => open("/replay")}>打开默认观察池</button>}
        </div>
      </div>
    );
  }
  return (
    <ReplayDesk key={[owner, params.toString(), version].join("/")} entry={entry} data={data} open={open} />
  );
}

function ReplayDesk({
  data,
  entry,
  open,
}: {
  data: ReplayWindow;
  entry: ReplayEntry;
  open: (url: string) => void;
}) {
  const canAccessUsMarket = useContext(UsMarketAccessContext);
  const c = useReplay(data, entry);
  const { stocks, dates } = data;
  const theme = useTerminalStore((s) => s.opticTheme);
  const toggle = useTerminalStore((s) => s.toggleOpticTheme);
  const current = dates[c.index];
  const stock = () => c.switchMode(c.mode === "stock" ? "rank" : "stock");
  const changePool = (symbols: string[]) => {
    const bounded = entry.cutoff || (!entry.pool.length && entry.day);
    if (!symbols.length) {
      open(bounded ? "/replay?day=" + current : "/replay");
      return;
    }
    const focus = symbols.includes(c.selected) ? c.selected : symbols[0];
    open(replayHref(symbols, current, focus, c.period) + (bounded ? "&cutoff=1" : ""));
  };

  return (
    <div className="rp-desk" data-expanded={c.expanded}>
      <header className="rp-mast">
        <Link href="/" className="rp-brand" aria-label="返回实盘看盘">
          <PgcBrandMark size={31} />
          PGC
        </Link>
        {canAccessUsMarket && (
          <div className="rp-exchange" role="group" aria-label="全局市场切换">
            <Link href="/" aria-current="true" title="返回 A 股看盘">
              A股
            </Link>
            <Link href="/us/options">美股</Link>
          </div>
        )}
        <nav aria-label="回放视图">
          {views.map(([key, title, Icon]) => (
            <button
              key={key}
              disabled={c.practice}
              aria-pressed={key === c.mode}
              onClick={() => c.switchMode(key)}
            >
              <Icon size={16} />
              {title}
            </button>
          ))}
        </nav>
        <div className="rp-tools">
          {c.practice ? (
            <time>{current}</time>
          ) : (
            <>
              <HistoryInfo entry={entry} dates={dates} c={c} />
              <JournalButton onPause={c.pause} onRestore={(...args) => open(replayHref(...args))} />
            </>
          )}
          <button className="rp-icon" title="切换明暗主题" aria-label="切换明暗主题" onClick={toggle}>
            {isLightTheme(theme) ? <Moon size={17} /> : <Sun size={17} />}
          </button>
          <Link className="rp-icon" title="退出回放，返回复盘" aria-label="返回盘后复盘" href="/review">
            <ArrowLeft size={17} />
          </Link>
        </div>
      </header>
      <div className="rp-body">
        <ObservationPool stocks={stocks} c={c} />
        <section className="rp-stage" aria-label="联动分析">
          <ChartTools c={c} stocks={stocks} />
          <div className="rp-surface">
            <ReplaySurface
              mode={c.mode}
              dates={dates}
              stocks={stocks}
              index={c.index}
              period={c.period}
              selected={c.selected}
              peer={c.peer}
              span={c.span}
              playing={c.playing}
              averages={c.averages}
              marks={c.marks}
              onSeek={c.seek}
              onCompare={c.compare}
              onSelect={c.choose}
              onOpenStock={stock}
            />
          </div>
          <div className="rp-foot">
            <div className="rp-desktop-hint">
              <MousePointer2 size={14} />
              {c.practice
                ? "判断次日强弱，选定后揭晓"
                : c.mode === "rank"
                  ? "点击轨迹回到当天，按住 Shift 选股对照"
                  : c.mode === "stock"
                    ? "移动查看日线，点击回到当天"
                    : "同日起算，点击曲线回到当天"}
            </div>
            <div className="rp-mobile-picker">
              <Rows3 size={14} />
              <StockPicker c={c} stocks={stocks} />
              <button
                className="rp-icon"
                aria-label="更换观察池"
                disabled={c.practice}
                onClick={() => {
                  c.pause();
                  c.setEdit(true);
                }}
              >
                <Search size={15} />
              </button>
            </div>
            <button
              className="rp-exercise"
              onClick={c.practice ? c.exit : c.start}
              disabled={!c.practice && !c.canPractice}
              title={c.canPractice ? "判断下一交易日的名次变化" : "当前观察池缺少连续两日可比名次"}
            >
              <Timer size={15} />
              {c.practice ? "退出练习" : "回放练习"}
            </button>
          </div>
        </section>
        <div className="rp-journal">
          <ReplayJournal
            {...data}
            index={c.index}
            selected={c.selected}
            period={c.period}
            mode={c.mode}
            onSeek={c.seek}
            onPause={c.pause}
            practice={c.practice}
            onStart={c.start}
            onReveal={c.reveal}
            onExit={c.exit}
            onStock={stock}
            onDuo={() => c.compare(c.selected)}
          />
        </div>
      </div>
      <ReplayTimeline {...data} c={c} />
      {c.edit && <PoolEditor c={c} stocks={stocks} apply={changePool} />}
    </div>
  );
}

type ToolsProps = { c: ReplayControls; stocks: ReplayStock[] };

function StockPicker({ c, stocks, peer }: ToolsProps & { peer?: boolean }) {
  return (
    <PrecisionSelect
      aria-label={peer ? "对照股票" : "当前股票"}
      disabled={c.practice}
      className="max-w-[98px] font-semibold md:max-w-[130px]"
      value={peer ? c.peer : c.selected}
      onChange={(symbol) => peer ? c.compare(symbol) : c.choose(symbol)}
      options={stocks.filter((s) => !peer || s.symbol !== c.selected).map((s) => [s.symbol, s.name] as const)}
    />
  );
}

function ChartTools({ c, stocks }: ToolsProps) {
  return (
    <div className="rp-stage-head">
      {c.mode === "rank" ? (
        <>
          <h1>强弱轨迹</h1>
          <span>按{c.period === 1 ? "单日" : c.period + "日"}收盘涨跌幅排名</span>
          <div className="rp-switch">
            {([1, 3, 5] as const).map((n) => (
              <button
                key={n}
                disabled={c.practice}
                aria-pressed={n === c.period}
                onClick={() => {
                  c.pause();
                  c.setPeriod(n);
                }}
              >
                {n === 1 ? "单日" : n + "日"}
              </button>
            ))}
          </div>
        </>
      ) : c.mode === "stock" ? (
        <>
          <StockPicker c={c} stocks={stocks} />
          <span>日线 · 未复权</span>
          <div className="rp-switch">
            <button aria-pressed={c.averages} onClick={() => c.setAverages(!c.averages)}>
              均线
            </button>
            <button aria-pressed={c.marks} onClick={() => c.setMarks(!c.marks)}>
              标注
            </button>
          </div>
        </>
      ) : (
        <>
          <StockPicker c={c} stocks={stocks} />
          <button
            className="rp-icon"
            title="交换两只股票"
            aria-label="交换两只股票"
            onClick={() => c.choose(c.peer)}
          >
            <GitCompareArrows size={15} />
          </button>
          <StockPicker c={c} stocks={stocks} peer />
          <div className="rp-switch">
            {([5, 10, 20] as const).map((n) => (
              <button
                key={n}
                aria-pressed={n === c.span}
                onClick={() => {
                  c.pause();
                  c.setSpan(n);
                }}
              >
                {n}日
              </button>
            ))}
          </div>
        </>
      )}
      <button
        className="rp-icon rp-expand"
        disabled={c.practice}
        aria-label={c.expanded ? "退出专注" : "专注图表"}
        title="专注图表（F）"
        onClick={() => c.expand(!c.expanded)}
      >
        {c.expanded ? <Minimize2 size={17} /> : <Maximize2 size={17} />}
      </button>
    </div>
  );
}

function HistoryInfo({ c, entry, dates }: { c: ReplayControls; entry: ReplayEntry; dates: string[] }) {
  const [day, setDay] = useState("");
  const source = entry.pool.length
    ? "从选股、手记或自选带入的固定股票"
    : entry.focus
      ? "从个股带入，另取首日成交额靠前的股票"
      : "按首个交易日成交额取前九只";
  return (
    <Dialog.Root
      onOpenChange={(open) => {
        if (open) {
          c.pause();
          setDay(dates[c.index]);
        }
      }}
    >
      <Dialog.Trigger className="rp-history" aria-label="历史回放日期与口径" title="切换日期与查看计算口径">
        <History size={16} />
        <span>历史回放</span>
        <time>{dates[c.index].replaceAll("-", ".")}</time>
      </Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className="rp-overlay" />
        <Dialog.Content className="rp-modal">
          <div className="rp-modal-title">
            <Dialog.Title>历史回放</Dialog.Title>
            <Dialog.Close aria-label="关闭" className="rp-icon">
              <X size={18} />
            </Dialog.Close>
          </div>
          <Dialog.Description>本地日线快照 · {dates.length} 个交易日 · 未复权</Dialog.Description>
          <div className="rp-method">
            <p>{source}。池内名次只反映这组股票，选股时点、停牌和除权除息都可能影响结果。</p>
            <p>
              涨跌幅按区间两端的收盘价计算。缺价不排名，同幅并列。下方柱子表示当日上涨和下跌家数，向上为涨、向下为跌。首日缺少前收盘价，后续行情随播放揭晓。
            </p>
            <p>快照可能有补录或修订，无法还原当时已公布的完整信息。</p>
          </div>
          <div className="rp-actions">
            <PrecisionSelect
              value={day}
              onChange={setDay}
              aria-label="跳转交易日"
              className="max-w-[150px]"
              options={dates.map((d) => [d, d] as const)}
            />
            <Dialog.Close className="rp-primary" onClick={() => c.seek(dates.indexOf(day))}>
              跳到当天
            </Dialog.Close>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
