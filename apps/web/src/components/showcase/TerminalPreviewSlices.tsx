"use client";

import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { Pause, Play } from "lucide-react";
import { DefenseMicroTheater } from "./DefenseMicroTheater";
import { AdvisorScene, AuctionScene, HotmoneyScene } from "./ShowcaseScenes";

const scenes = {
  auction: { time: "09:25", label: "竞价定格", short: "竞价", Scene: AuctionScene },
  defense: { time: "09:42", label: "图上战术卡尺", short: "卡尺", Scene: DefenseMicroTheater },
  advisor: { time: "10:18", label: "AI 参谋落图", short: "参谋", Scene: AdvisorScene },
  hotmoney: { time: "15:25", label: "龙虎游资与连板", short: "游资", Scene: HotmoneyScene },
};

export type PreviewSliceKey = keyof typeof scenes;

export interface TerminalPreviewSlicesProps {
  slices?: PreviewSliceKey[];
  defaultSlice?: PreviewSliceKey;
  compact?: boolean;
  autoPlay?: boolean;
  intervalMs?: number;
  instanceId?: string;
}

// The rail and each beat share one elapsed time. Pausing keeps the fractional
// position, even when the form re-renders for every keystroke.
function useSceneClock(running: boolean, intervalMs: number, count: number, initial: number) {
  const [index, setIndex] = useState(initial);
  const [progress, setProgress] = useState(0);
  const elapsed = useRef(0);
  const rail = useRef<HTMLSpanElement>(null);
  const duration = Number.isFinite(intervalMs) && intervalMs > 0 ? intervalMs : 6000;

  useEffect(() => {
    if (!running) return;
    let previous = performance.now();
    let painted = previous;
    let request: number;
    const tick = (now: number) => {
      elapsed.current += Math.max(0, now - previous);
      previous = now;
      if (elapsed.current >= duration) {
        elapsed.current %= duration;
        setIndex((i) => (i + 1) % count);
        painted = 0;
      }
      const fraction = elapsed.current / duration;
      if (rail.current) rail.current.style.transform = `scaleX(${fraction})`;
      // Only the hairline needs every frame. Numbers change in readable ticks.
      if (now - painted >= 60) {
        setProgress(fraction);
        painted = now;
      }
      request = window.requestAnimationFrame(tick);
    };
    request = window.requestAnimationFrame(tick);
    return () => window.cancelAnimationFrame(request);
  }, [running, duration, count]);

  function select(i: number) {
    elapsed.current = 0;
    setIndex(i);
    setProgress(0);
    if (rail.current) rail.current.style.transform = "scaleX(0)";
  }
  return { index, progress, select, rail, seconds: Math.floor(progress * duration / 1000) % 60 };
}

export function TerminalPreviewSlices({
  slices = ["auction", "defense", "advisor", "hotmoney"],
  defaultSlice,
  compact = false,
  autoPlay = false,
  intervalMs = 6000,
  instanceId = "preview",
}: TerminalPreviewSlicesProps) {
  const keys: PreviewSliceKey[] = slices.length ? slices : ["auction"];
  const [paused, setPaused] = useState(false);
  const [hovered, setHovered] = useState(false);
  const [reduced, setReduced] = useState(false);
  const [visible, setVisible] = useState(false);
  const container = useRef<HTMLDivElement>(null);

  // Never read client media during hydration. Observe subsequent OS changes too.
  useEffect(() => {
    const preference = window.matchMedia("(prefers-reduced-motion: reduce)");
    const update = () => setReduced(preference.matches);
    update();
    preference.addEventListener("change", update);
    const observer = new IntersectionObserver(([entry]) => setVisible(entry.isIntersecting));
    if (container.current) observer.observe(container.current);
    return () => {
      preference.removeEventListener("change", update);
      observer.disconnect();
    };
  }, []);

  const running = visible && autoPlay && !paused && !hovered && !reduced && keys.length > 1;
  const initial = defaultSlice ? Math.max(0, keys.indexOf(defaultSlice)) : 0;
  const { index, progress, select, rail, seconds } = useSceneClock(running, intervalMs, keys.length, initial);
  const active = keys[index] ?? keys[0];
  const { Scene, time } = scenes[active];
  // A manual tab opened under the pointer should show the finished example.
  // When pausing an act in progress, leave the current reading untouched.
  const still = reduced || (!running && progress === 0);

  function changeTab(event: KeyboardEvent<HTMLButtonElement>, i: number) {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    event.preventDefault();
    const next = (i + (event.key === "ArrowRight" ? 1 : -1) + keys.length) % keys.length;
    select(next);
    document.getElementById(`${instanceId}-${keys[next]}`)?.focus();
  }

  return (
    <div
      ref={container}
      data-preview={instanceId}
      data-playing={running}
      onPointerEnter={(e) => { if (e.pointerType === "mouse") setHovered(true); }}
      onPointerLeave={() => setHovered(false)}
      className="overflow-hidden rounded-md border border-line-strong bg-panel text-xs shadow-xl"
    >
      <div className="flex items-center gap-2 border-b border-hairline bg-rail px-3 py-2 text-[11px] text-ink2">
        <span className="mr-1 flex gap-1" aria-hidden>
          {["bg-optic", "bg-gold", "bg-ink2"].map((color) => (
            <i key={color} className={`h-1.5 w-1.5 rounded-full ${color}`} />
          ))}
        </span>
        <span>看盘示例</span>
        <time className="font-mono-num ml-auto rounded border border-hairline px-2 py-1 tabular-nums text-ink1">
          {time}:{String(seconds).padStart(2, "0")}
        </time>
        <button
          type="button"
          aria-label={reduced ? "手动切换" : paused ? "恢复自动演播" : "暂停自动演播"}
          disabled={!autoPlay || reduced}
          onClick={() => setPaused((value) => !value)}
          className="inline-flex h-7 items-center justify-center gap-1 rounded px-1 hover:bg-subtle sm:min-w-20"
        >
          {paused ? <Play size={13} /> : <Pause size={13} />}
          <span>{reduced ? "手动切换" : !autoPlay || paused ? "已暂停" : hovered ? "悬停暂停" : "自动演播"}</span>
        </button>
      </div>
      <div role="tablist" aria-label="工作台核心场景预览" className="flex divide-x divide-hairline border-b border-hairline">
        {keys.map((key, i) => (
          <button
            key={key}
            type="button"
            role="tab"
            id={`${instanceId}-${key}`}
            aria-selected={key === active}
            aria-controls={`${instanceId}-panel`}
            tabIndex={key === active ? 0 : -1}
            onClick={() => select(i)}
            onKeyDown={(event) => changeTab(event, i)}
            className="relative flex-1 whitespace-nowrap py-3 text-ink2 hover:text-ink1 aria-selected:bg-subtle aria-selected:font-bold aria-selected:text-ink1"
          >
            <span className="sm:hidden">{scenes[key].short}</span>
            <span className="hidden sm:inline">{scenes[key].label}</span>
            {key === active && (
              <span className="absolute inset-x-0 bottom-0 h-0.5 bg-optic/25 motion-reduce:bg-optic" aria-hidden>
                <span ref={rail} className="block h-full origin-left scale-x-0 bg-optic" />
              </span>
            )}
          </button>
        ))}
      </div>
      <div
        role="tabpanel"
        aria-labelledby={`${instanceId}-${active}`}
        id={`${instanceId}-panel`}
        className={compact ? "p-3.5" : "p-3 sm:p-5"}
      >
        <Scene progress={still ? 1 : progress} />
      </div>
    </div>
  );
}
