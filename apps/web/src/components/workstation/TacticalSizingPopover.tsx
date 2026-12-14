"use client";

import { useEffect, useRef, useState } from "react";
import { formatWeight, sizeScenario, type Lines } from "@/lib/riskScenario";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { Amount, money, useSandboxBudget } from "./SandboxAmount";
import styles from "./TacticalLayer.module.css";

export function TacticalSizingChip({ lines }: { lines: Lines }) {
  const capitalWan = useTerminalStore((s) => s.sandboxCapitalWan);
  const riskPct = useTerminalStore((s) => s.sandboxRiskPct);
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const sizing = sizeScenario(lines, { capitalWan, riskPct });
  useEffect(() => {
    if (!open) return;
    function outside(event: PointerEvent) {
      if (!root.current?.contains(event.target as Node)) setOpen(false);
    }
    function escape(event: KeyboardEvent) {
      if (event.key !== "Escape") return;
      event.preventDefault();
      event.stopPropagation();
      setOpen(false);
      trigger.current?.focus({ preventScroll: true });
    }
    document.addEventListener("pointerdown", outside, true);
    window.addEventListener("keydown", escape, true);
    return () => {
      document.removeEventListener("pointerdown", outside, true);
      window.removeEventListener("keydown", escape, true);
    };
  }, [open]);
  return (
    <div ref={root} className={styles.sizing}>
      <button
        type="button"
        ref={trigger}
        className={styles.primary}
        title="点击调整资金与单笔限亏比例"
        aria-expanded={open}
        aria-haspopup="dialog"
        onClick={() => setOpen(!open)}
      >
        {!sizing ? "核对资金" : sizing.shares
          ? "建议 " + sizing.shares.toLocaleString("zh-CN") + "股 · " + formatWeight(sizing.weight)
          : "不足100股"}
      </button>
      {open && <TacticalSizingPopover lines={lines} close={() => setOpen(false)} />}
    </div>
  );
}

export function TacticalSizingPopover({ lines, close }: { lines: Lines; close: () => void }) {
  const { capitalWan, riskPct, setCapitalWan, setRiskPct } = useSandboxBudget();
  const sizing = sizeScenario(lines, { capitalWan, riskPct });
  function expand() {
    const desk = useTerminalStore.getState();
    if (!sizing || desk.privacyMode || desk.hideSymbols || desk.hideResearch) return;
    desk.setCustomPrices({ ...lines, symbol: desk.activeSymbol, pinned: true });
    desk.setShowRiskSandbox(true);
    close();
  }
  return (
    <div role="dialog" aria-label="仓位试算" className={styles.budget}>
      <div className="grid grid-cols-2 gap-2">
        <label>
          资金（万）
          <Amount title="资金（万）" value={capitalWan} max={1e6} onChange={setCapitalWan} />
        </label>
        <label>
          单笔限亏（%）
          <Amount title="单笔限亏（%）" value={riskPct} max={100} onChange={setRiskPct} />
        </label>
      </div>
      {sizing ? (
        <>
          <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-2 gap-y-1">
            <dt>建议股数</dt><dd>{sizing.shares.toLocaleString("zh-CN")} 股</dd>
            <dt>仓位占比</dt><dd>{formatWeight(sizing.weight)}</dd>
            <dt>约需资金</dt><dd>{money(sizing.cost)}</dd>
            <dt>达目标</dt><dd className="text-up">+{money(sizing.profit)}</dd>
            <dt>触防守</dt><dd className="text-down">−{money(sizing.loss)}</dd>
            <dt>限亏额</dt><dd>{money(sizing.limit)}</dd>
          </dl>
          {!sizing.shares && <p className="text-gold">按当前资金与限亏不足 100 股</p>}
        </>
      ) : <p className="text-gold">请输入有效资金和单笔限亏比例</p>}
      <button type="button" className={styles.primary} disabled={!sizing} onClick={expand}>
        打开完整沙盘
      </button>
    </div>
  );
}
