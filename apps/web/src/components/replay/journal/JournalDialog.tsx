"use client";

import * as Dialog from "@radix-ui/react-dialog";
import { Check, ChevronRight, Info, PenLine, TriangleAlert, X } from "lucide-react";
import { useState, type ReactElement, type ReactNode } from "react";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { type dayInfo, pct, price } from "./journal";
import { useReplayWriter } from "./useReplayBook";
import styles from "./journal.module.css";

export function JournalDialog({
  title,
  onPause,
  trigger,
  children,
}: {
  title: string;
  onPause: () => void;
  trigger: ReactElement;
  children: (close: () => void) => ReactNode;
}) {
  const [open, setOpen] = useState(false);
  return (
    <Dialog.Root
      open={open}
      onOpenChange={(next) => {
        if (next) onPause();
        setOpen(next);
      }}
    >
      <Dialog.Trigger asChild>{trigger}</Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className={styles.overlay} />
        <Dialog.Content aria-describedby={undefined} className={styles.modal}>
          <div className={styles.top}>
            <Dialog.Title>{title}</Dialog.Title>
            <Dialog.Close className={styles.icon} aria-label="关闭">
              <X size={17} />
            </Dialog.Close>
          </div>
          <div className={styles.content}>{open && children(() => setOpen(false))}</div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

type Props = { info: NonNullable<ReturnType<typeof dayInfo>>; day: string; onPause: () => void };

export function MethodDialog({ info, day, onPause }: Props) {
  const { stock, bar, prior, dayRate, gap, warning, count } = info;
  const label = warning
    ? "涨跌幅口径有差异"
    : gap == null
      ? "缺少可核对的涨跌幅"
      : "收盘计算与原记录基本一致";
  const Icon = warning ? TriangleAlert : gap == null ? Info : Check;
  return (
    <JournalDialog
      title="数据与计算口径"
      onPause={onPause}
      trigger={
        <button className={styles.method} data-warn={warning} title="数据与计算口径">
          <Icon size={15} />
          {label}
          <ChevronRight size={14} />
        </button>
      }
    >
      {() => (
        <>
          <h3>
            {stock.name}　<time>{day}</time>
          </h3>
          <dl className={styles.audit}>
            <div>
              <dt>上日收盘</dt>
              <dd>{price(prior?.close)}</dd>
            </div>
            <div>
              <dt>本日收盘</dt>
              <dd>{price(bar?.close)}</dd>
            </div>
            <div>
              <dt>按收盘价计算</dt>
              <dd>{pct(dayRate)}</dd>
            </div>
            <div>
              <dt>原记录涨跌幅</dt>
              <dd>{pct(bar?.pct_chg)}</dd>
            </div>
          </dl>
          <p>
            {gap == null
              ? "缺少相邻交易日收盘价或原记录，无法比较。"
              : warning
                ? "两者相差 " + gap.toFixed(3) + " 个百分点。缺少复权及昨收口径资料，无法确定原因。"
                : "两者相差不超过 0.05 个百分点。"}
          </p>
          <p>
            报价旁的涨跌幅按相邻两个交易日的收盘价计算。区间涨跌幅为期末收盘价除以起点收盘价再减一，未另作复权。
          </p>
          <p>本次排名有 {count} 只股票可比。缺少起点或期末收盘价的股票不参与排名，同值并列。</p>
        </>
      )}
    </JournalDialog>
  );
}

export function CaptureDialog({ info, day, onPause }: Props) {
  const { owner, save, saving } = useReplayWriter();
  const push = useTerminalStore((s) => s.pushToast);
  const [error, setError] = useState("");
  const { stock, evidence, quote } = info;
  return (
    <JournalDialog
      key={owner ?? "guest"}
      title="记下这一天"
      onPause={() => {
        onPause();
        setError("");
      }}
      trigger={
        <button className={styles.primary}>
          <PenLine size={15} />
          记下这一天
        </button>
      }
    >
      {(close) => (
        <form
          onSubmit={async (event) => {
            event.preventDefault();
            const data = new FormData(event.currentTarget);
            const thesis = String(data.get("thesis") ?? "").trim();
            const counter = String(data.get("counter") ?? "").trim();
            if (!thesis) {
              setError("请先写下你的判断。");
              return;
            }
            setError("");
            const title = "强弱回放 · " + stock.name + " · " + day;
            if (!(await save({ title, symbol: stock.symbol, thesis, counter, evidence, deadline: null }))) {
              setError("暂时无法保存，请稍后重试。");
              return;
            }
            close();
            push({ title: owner ? "已存入个人研究档案" : "手记已暂存，可在研究手记中导出", tone: "success" });
          }}
        >
          <h3>
            {stock.name}　<time>{day}</time>
          </h3>
          <p className={styles.quoteRef}>
            {quote.split("　").map((fact) => (
              <span key={fact}>{fact}</span>
            ))}
            {info.warning && <span>涨跌幅口径有差异</span>}
          </p>
          <label>
            我的判断
            <textarea
              name="thesis"
              placeholder="哪一段变化值得继续观察？"
              required
              rows={4}
              maxLength={2000}
            />
          </label>
          <label>
            什么会推翻判断
            <textarea name="counter" placeholder="写下下一次要核对的变化（可选）" rows={2} maxLength={2000} />
          </label>
          <p>{owner ? "同步到个人研究档案，仅自己可见。" : "游客手记只在本页暂存，刷新或登录前请先导出。"}</p>
          {error && (
            <p role="alert" className={styles.warning}>
              {error}
            </p>
          )}
          <button className={styles.primary} disabled={saving}>
            {saving ? "正在保存…" : owner ? "保存到个人档案" : "保存在本页"}
          </button>
        </form>
      )}
    </JournalDialog>
  );
}
