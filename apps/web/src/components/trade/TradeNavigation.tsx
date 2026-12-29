"use client";

import { useId } from "react";
import { LayoutGroup, m } from "motion/react";
import { ArrowLeft, Eye, EyeOff, PanelRightClose, Plus, RefreshCw } from "lucide-react";
import { UnderlineTabs } from "@/components/shared/UnderlineTabs";
import { MOTION_TRANSITIONS } from "@/lib/motionPresets";
import { useMotionGuard } from "@/lib/useMotionGuard";
import { BookControl } from "./BookControl";
import { TradeImport } from "./TradeImport";
import { labels, ledgerSection, type Account, type Journal, type LedgerSection, type TradeTab } from "./journal";
import css from "./TradeDesk.module.css";

type BarProps = {
  tab: TradeTab;
  open: (target: TradeTab) => void;
  journal?: Journal;
  account: Account;
  selectAccount: (next: Account) => void;
  userId: string;
  token: string;
  book: string;
  setBook: (id: string) => void;
  pending: boolean;
  refreshing: boolean;
  failed: boolean;
  refresh: () => void;
  hidden: boolean;
  togglePrivacy: () => void;
  expanded: boolean;
  mobile: boolean;
  toggleComposer: () => void;
};

export function TradeNavigation({
  tab, open, journal, account, selectAccount, userId, token, book, setBook,
  pending, refreshing, failed, refresh, hidden, togglePrivacy, expanded, mobile, toggleComposer,
}: BarProps) {
  const counts = hidden ? undefined : journal;
  const section = ledgerSection(tab);
  const ToggleIcon = !expanded ? Plus : mobile ? ArrowLeft : PanelRightClose;
  const accountRailId = useId();
  const { hydrated, reducedMotion, themeSwitching } = useMotionGuard();
  const railActive = hydrated && !reducedMotion;
  const railTransition = themeSwitching ? MOTION_TRANSITIONS.instant : MOTION_TRANSITIONS.rail;
  return (
    <header className={css.bar}>
      <h1 className="sr-only">计划与账本</h1>
      <UnderlineTabs<LedgerSection>
        size="inline"
        items={[
          { key: "plan", label: "今日预案" },
          { key: "positions", label: "持仓", badge: counts?.positions.length || null },
          { key: "fills", label: "成交", badge: counts?.fills.length || null },
          { key: "insights", label: "统计与复盘" },
        ]}
        activeKey={section}
        onChange={(key) => open(key === "insights" ? "review" : key)}
        ariaLabel="计划与账本"
      />
      {section !== "plan" && (
        <div className={css.tools}>
          {(() => {
            const segments = (
              <div
                className={css.segments}
                role="group"
                aria-label="交易账户"
                data-motion-rail={railActive ? "true" : undefined}
              >
                {(["actual", "paper"] as const).map((id) => {
                  const active = account === id;
                  return (
                    <button
                      key={id}
                      type="button"
                      disabled={pending}
                      aria-pressed={active}
                      onClick={() => selectAccount(id)}
                      className={`relative isolate ${active && railActive ? "!bg-transparent !shadow-none" : ""}`}
                    >
                      {labels[id]}
                      {active && railActive && (
                        <m.span
                          aria-hidden="true"
                          layoutId={`trade-account-pill-${accountRailId}`}
                          transition={railTransition}
                          className="pointer-events-none absolute inset-0 -z-10 rounded-subtle bg-[rgb(var(--book-color,var(--control-rgb))/.12)] shadow-sm"
                        />
                      )}
                    </button>
                  );
                })}
              </div>
            );
            return railActive ? <LayoutGroup id={`trade-account-rail-${accountRailId}`}>{segments}</LayoutGroup> : segments;
          })()}
          {account === "actual" && !hidden && (
            <BookControl owner={userId} token={token} market="CN_A" value={book} onChange={setBook} disabled={pending} />
          )}
          {journal && !hidden && (
            <TradeImport key={account + book} journal={journal} disabled={pending || failed || refreshing} />
          )}
          <button
            type="button"
            className="desk-button"
            title={hidden ? "显示交易信息" : "隐藏交易信息"}
            aria-pressed={hidden}
            onClick={togglePrivacy}
          >
            {hidden ? <EyeOff size={16} /> : <Eye size={16} />}
          </button>
          <button type="button" className="desk-button" title="刷新账本" onClick={refresh} disabled={refreshing || pending || hidden}>
            <RefreshCw size={14} className={refreshing ? "animate-spin" : ""} />
          </button>
          <button
            type="button"
            className={css.secondary}
            aria-expanded={expanded}
            aria-controls={counts ? "trade-composer" : undefined}
            title={expanded ? "收起记一笔" : "展开记一笔"}
            onClick={toggleComposer}
            disabled={!counts}
          >
            <ToggleIcon size={14} />
            {mobile && expanded ? "返回" : "记一笔"}
          </button>
        </div>
      )}
    </header>
  );
}

const reviews = [
  ["review", "三分钟复盘"], ["risk", "风险体检"], ["history", "历史档案"], ["reports", "周期报告"],
] as const;

export function TradeFilters({
  tab, open, total, mistakes, successes,
}: Pick<BarProps, "tab" | "open"> & { total: number; mistakes: number; successes: number }) {
  const section = ledgerSection(tab);
  if (section === "positions" || section === "plan") return null;
  const fills = [
    ["fills", "全部成交", total], ["mistakes", "交易错题", mistakes], ["success", "成功案例", successes],
  ] as const;
  return (
    <div className={css.filters}>
      {section === "fills" ? (
        <div role="group" aria-label="筛选成交" className={css.pills}>
          {fills.map(([key, label, count]) => (
            <button key={key} aria-pressed={key === tab} onClick={() => open(key)}>
              {label} <span className="font-mono-num tabular-nums">({count})</span>
            </button>
          ))}
        </div>
      ) : (
        <div role="group" aria-label="统计与复盘" className={css.segments}>
          {reviews.map(([key, label]) => (
            <button key={key} aria-pressed={key === tab} onClick={() => open(key)}>{label}</button>
          ))}
        </div>
      )}
    </div>
  );
}
