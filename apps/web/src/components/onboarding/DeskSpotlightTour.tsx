"use client";

import * as Dialog from "@radix-ui/react-dialog";
import { useLayoutEffect, useRef, useState, type KeyboardEvent } from "react";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import {
  placeCard,
  resolveVisibleAnchor,
  visibleTarget,
  type AnchorCandidate,
  type TourSurface,
} from "./spotlightGeometry";

type TourStepDef = {
  target: string;
  desktop: { title: string; copy: string };
  mobile?: { title: string; copy: string };
};

const TOUR_STEPS: readonly TourStepDef[] = [
  {
    target: "nav-rail",
    desktop: {
      title: "01 · 活体交易日时间轨",
      copy: "顺着 08:45 早盘、09:30 盘中、选股与 AI 到 15:00 盘后一轨直达 6 大核心工作台，右上工具箱收纳速记、练盘与偏好设置。",
    },
    mobile: {
      title: "01 · 底部主导航与更多工作台",
      copy: "底部直达看盘、全景、选股与计划账本，点右下角「更多」即可进入 AI 情报室、盘后复盘、连板梯队、产业全景与 K 线练盘。",
    },
  },
  {
    target: "tactical-chart",
    desktop: {
      title: "02 · K 线三色战术带与实时算仓",
      copy: "点击「落子推演」或按 T 键，在主图直接拖拽目标、入场与防守三色带，右上卡尺实时算盈亏比与建议股数，并可一键挂双价盯盘。",
    },
  },
  {
    target: "quick-fill",
    desktop: {
      title: "03 · 盘中 B 键速记成交",
      copy: "看盘时按 B 键或点此打开右侧速记抽屉，区分实盘冰青与模拟琥珀金双轨记账，保存后自动在不复权日线标出成交点。",
    },
    mobile: {
      title: "03 · 盘中速记成交",
      copy: "点此打开速记抽屉，区分实盘冰青与模拟琥珀金双轨记账，保存后自动在不复权日线标出成交点。",
    },
  },
  {
    target: "copilot-pane",
    desktop: {
      title: "04 · AI 副驾驶与盯盘规则",
      copy: "随时追问当前标的量价结构与均线位置，合法价位建议可一键落入主图战术带。切换页签即可管理情报、雷达与到价提醒。",
    },
    mobile: {
      title: "04 · 切换 AI 副驾驶与盯盘规则",
      copy: "点击此处切到「副驾驶」面板，随时追问当前标的量价结构与均线位置，并管理情报、雷达与到价提醒。",
    },
  },
];

export function resolveTourStep(stepIndex: number, surface: TourSurface) {
  const def = TOUR_STEPS[Math.max(0, Math.min(TOUR_STEPS.length - 1, stepIndex))];
  const content = surface === "mobile" && def.mobile ? def.mobile : def.desktop;
  return { target: def.target, ...content };
}

type Frame = ReturnType<typeof visibleTarget>;

function Scrim({ frame }: { frame: Frame }) {
  if (!frame) return <div className="absolute inset-0 bg-black/60" />;
  const { left, right, top, bottom } = frame;
  const height = bottom - top;
  return (
    <div aria-hidden className="pointer-events-none absolute inset-0">
      <div className="absolute inset-x-0 top-0 bg-black/60" style={{ height: top }} />
      <div className="absolute inset-x-0 bottom-0 bg-black/60" style={{ top: bottom }} />
      <div className="absolute left-0 bg-black/60" style={{ top, height, width: left }} />
      <div className="absolute right-0 bg-black/60" style={{ top, height, left: right }} />
      <div
        data-tour-spotlight=""
        className="absolute border border-optic"
        style={{ top, left, height, width: right - left }}
      >
        {["left-0 top-0 border-l-2 border-t-2", "right-0 top-0 border-r-2 border-t-2",
          "bottom-0 left-0 border-b-2 border-l-2", "bottom-0 right-0 border-b-2 border-r-2"].map((corner) => (
          <i key={corner} className={`absolute h-2 w-2 border-optic ${corner}`} />
        ))}
      </div>
    </div>
  );
}

// The chart and assistant can mount after the route becomes ready. Track both
// desktop and mobile copies of a control, and highlight the one actually visible.
function useSpotlight(target: string) {
  const card = useRef<HTMLDivElement>(null);
  const [layout, setLayout] = useState<{ frame: Frame; left: number; top: number; surface: TourSurface }>();
  useLayoutEffect(() => {
    const element = card.current;
    if (!element) return;
    const resize = new ResizeObserver(measure);
    resize.observe(element);
    function measure() {
      if (!element) return;
      const viewport = { width: window.innerWidth, height: window.innerHeight };
      const candidates: AnchorCandidate[] = [];
      for (const node of document.querySelectorAll(`[data-tour="${target}"]`)) {
        resize.observe(node);
        const style = getComputedStyle(node);
        const rect = node.getBoundingClientRect();
        const surfaceAttr = node.getAttribute("data-tour-surface");
        candidates.push({
          rect,
          visible: style.display !== "none" && style.visibility === "visible",
          surface: surfaceAttr === "mobile" ? "mobile" : "desktop",
        });
      }
      const { frame, surface } = resolveVisibleAnchor(candidates, viewport);
      const position = placeCard(frame, element.getBoundingClientRect(), viewport);
      setLayout((old) => old && old.top === position.top && old.left === position.left &&
        old.surface === surface &&
        old.frame?.left === frame?.left && old.frame?.right === frame?.right &&
        old.frame?.top === frame?.top && old.frame?.bottom === frame?.bottom
        ? old : { frame, surface, ...position });
    }

    const changes = new MutationObserver(measure);
    const workspace = document.querySelector("main[data-workspace]");
    if (workspace) changes.observe(workspace, { childList: true, subtree: true });
    measure();
    window.addEventListener("resize", measure);
    window.addEventListener("scroll", measure, true);
    return () => {
      resize.disconnect();
      changes.disconnect();
      window.removeEventListener("resize", measure);
      window.removeEventListener("scroll", measure, true);
    };
  }, [target]);
  return { card, layout };
}

function TourCard() {
  const step = useTerminalStore((s) => s.onboardingStep);
  const target = TOUR_STEPS[step].target;
  const { card, layout } = useSpotlight(target);
  const { title, copy } = resolveTourStep(step, layout?.surface ?? "desktop");
  const last = step === TOUR_STEPS.length - 1;
  const next = useRef<HTMLButtonElement>(null);
  const setStage = useTerminalStore((s) => s.setOnboardingStage);
  const close = useTerminalStore((s) => s.closeOnboarding);
  const pushToast = useTerminalStore((s) => s.pushToast);
  const userId = useAuthStore((s) => s.authUser?.user_id);

  function advance() {
    if (!last) return setStage("tour", step + 1);
    close(userId);
    pushToast({ title: "已完成新手引导，右上角头像菜单随时可重温", tone: "success" });
  }

  function handleKey(event: KeyboardEvent) {
    if (event.nativeEvent.isComposing || event.altKey || event.metaKey || event.ctrlKey) return;
    if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
      event.preventDefault();
      next.current?.focus();
      if (event.key === "ArrowRight") advance();
      else if (step > 0) setStage("tour", step - 1);
    } else if (event.key === "Enter" && !(event.target instanceof HTMLButtonElement)) {
      event.preventDefault();
      advance();
    }
  }

  return (
    <Dialog.Content
      className="fixed inset-0 z-[95] overflow-hidden text-ink1"
      onOpenAutoFocus={(event) => { event.preventDefault(); next.current?.focus(); }}
      onKeyDown={handleKey}
    >
      <Scrim frame={layout?.frame ?? null} />
      <div
        ref={card}
        style={{ left: layout?.left, top: layout?.top }}
        className="absolute max-h-[calc(100dvh-24px)] w-[min(340px,calc(100vw-24px))] overflow-auto rounded-md border border-line-strong bg-panel p-4 shadow-2xl"
      >
        <div className="mb-3 flex gap-1" aria-hidden>
          {TOUR_STEPS.map(({ target }, i) => (
            <i key={target} className={`h-0.5 flex-1 ${i <= step ? "bg-optic" : "bg-subtle"}`} />
          ))}
        </div>
        <div aria-live="polite" aria-atomic="true">
          <Dialog.Title className="font-mono-num text-sm font-bold tabular-nums">{title}</Dialog.Title>
          <Dialog.Description className="mt-2 text-[13px] leading-relaxed text-ink2">{copy}</Dialog.Description>
        </div>
        <footer className="mt-4 flex items-center gap-3 text-xs">
          <Dialog.Close className="mr-auto py-2 text-ink2 hover:text-ink1">跳过</Dialog.Close>
          {step > 0 && (
            <button type="button" onClick={() => { next.current?.focus(); setStage("tour", step - 1); }}>
              上一步
            </button>
          )}
          <button
            type="button"
            ref={next}
            onClick={advance}
            className="rounded bg-optic px-3 py-2 font-semibold tabular-nums text-[var(--control-ink)]"
          >
            {last ? "完成并开始看盘" : `下一步 (${step + 2}/4)`}
          </button>
        </footer>
      </div>
    </Dialog.Content>
  );
}

export function DeskSpotlightTour() {
  const userId = useAuthStore((s) => s.authUser?.user_id);
  const close = useTerminalStore((s) => s.closeOnboarding);
  return (
    <Dialog.Root open onOpenChange={(open) => { if (!open) close(userId); }}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-[94]" />
        <TourCard />
      </Dialog.Portal>
    </Dialog.Root>
  );
}
