"use client";

import * as Dialog from "@radix-ui/react-dialog";
import Link from "next/link";
import { ArrowUpRight, Download, Ellipsis, ImageDown, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { expectedClose } from "@/lib/domesticSession";
import { useQuoteClock } from "@/hooks/useQuoteClock";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { renderDailyReviewPoster } from "@/lib/reviewPosterExport";
import type { HotmoneyReviewPayload } from "@/types/terminal";
import css from "./ReviewActions.module.css";

type Report = { data: HotmoneyReviewPayload; current: boolean };

export function ReviewDestinations({ day }: { day: string }) {
  const [open, setOpen] = useState(false);
  const openDrillModal = useTerminalStore((s) => s.openDrillModal);
  const actions = [
    ["今日预案", "/trade?tab=plan"],
    ["个人复盘", "/trade?tab=review" + (day ? "&day=" + day : "")],
    ["交易错题", "/trade?tab=mistakes"],
  ];
  return (
    <>
      <nav className={css.destinations} aria-label="复盘类型">
        {actions.map(([label, url]) => (
          <Link key={label} href={url}>
            {label}
            <ArrowUpRight size={12} />
          </Link>
        ))}
        <button type="button" onClick={() => openDrillModal({ mode: "random" })}>
          K 线练盘
          <ArrowUpRight size={12} />
        </button>
      </nav>
      <Dialog.Root open={open} onOpenChange={setOpen}>
        <Dialog.Trigger aria-label="其他复盘入口" className={css.more}>
          <Ellipsis size={17} />
        </Dialog.Trigger>
        <Dialog.Portal>
          <Dialog.Overlay className={css.overlay} />
          <Dialog.Content className={css.shortcuts} aria-describedby={undefined}>
            <div className={css.title}>
              <Dialog.Title>前往复盘</Dialog.Title>
              <Dialog.Close aria-label="关闭复盘入口">
                <X size={16} />
              </Dialog.Close>
            </div>
            {actions.map(([label, url]) => (
              <Link key={label} href={url} onClick={() => setOpen(false)}>
                {label}
                <ArrowUpRight size={14} />
              </Link>
            ))}
            <button
              type="button"
              onClick={() => {
                setOpen(false);
                openDrillModal({ mode: "random" });
              }}
            >
              K 线盲测练盘
              <ArrowUpRight size={14} />
            </button>
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
    </>
  );
}

function Preview({ data, current }: Report) {
  const theme = useTerminalStore((s) => s.opticTheme);
  const scheme = useTerminalStore((s) => s.colorScheme);
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideResearch || s.hideSymbols);
  const picks = useTerminalStore((s) => s.sopPicks);
  const [include, setInclude] = useState(false);
  const [failed, setFailed] = useState(false);
  const host = useRef<HTMLDivElement>(null);
  const signedIn = useAuthStore((s) => !!s.authUser);
  const day = expectedClose(useQuoteClock());
  const allowed = signedIn && current && day === data.trade_date && !hidden && picks.length > 0;
  useEffect(() => {
    if (!allowed) setInclude(false);
  }, [allowed]);
  useEffect(() => {
    const box = host.current;
    if (!box) return;
    try {
      const canvas = renderDailyReviewPoster(data, allowed && include ? picks : [], theme, scheme);
      box.replaceChildren(canvas);
      setFailed(false);
    } catch {
      box.replaceChildren();
      setFailed(true);
    }
    return () => box.replaceChildren();
  }, [allowed, data, include, picks, theme, scheme]);

  function download() {
    const canvas = host.current?.querySelector("canvas");
    if (!canvas || (include && !allowed)) return;
    try {
      const link = document.createElement("a");
      link.download = "PGC复盘战报_" + data.trade_date + ".png";
      link.href = canvas.toDataURL("image/png");
      link.click();
    } catch {
      setFailed(true);
    }
  }

  return (
    <Dialog.Content className={css.preview}>
      <div className={css.title}>
        <Dialog.Title>
          战报预览　<time className="font-mono-num">{data.trade_date}</time>
        </Dialog.Title>
        <Dialog.Close aria-label="关闭战报">
          <X size={17} />
        </Dialog.Close>
      </div>
      <div className={css.image} ref={host} role="img" aria-label={data.trade_date + " 盘后战报"} />
      {failed && (
        <div role="alert" className="text-gold">
          图片生成失败，请关闭后重试。
        </div>
      )}
      <div className={css.footer}>
        <Dialog.Description asChild>
          {allowed ? (
            <label>
              <input type="checkbox" checked={include} onChange={(e) => setInclude(e.target.checked)} />
              附上当前明日观察的前 {Math.min(picks.length, 8)} 只股票代码
            </label>
          ) : (
            <p>仅导出当日市场信息，个人观察名单已隐藏。</p>
          )}
        </Dialog.Description>
        <button className={css.download} disabled={failed} onClick={download}>
          <Download size={15} />
          下载战报
        </button>
      </div>
    </Dialog.Content>
  );
}

export function ReviewExport(props: Report) {
  return (
    <Dialog.Root>
      <Dialog.Trigger
        type="button"
        title="预览与导出复盘战报"
        aria-label="导出复盘战报"
        className={css.export}
      >
        <ImageDown size={15} />
        <span>导出战报</span>
      </Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className={css.overlay} />
        <Preview {...props} />
      </Dialog.Portal>
    </Dialog.Root>
  );
}
