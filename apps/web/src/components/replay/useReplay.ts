import { composing } from "@/lib/composition";
import { useEffect, useState } from "react";
import { practiceIndex, type ReplayMode, type ReplayPeriod, type ReplayWindow } from "./model";
import type { ReplayEntry } from "./loadReplay";

export function useReplay({ dates, stocks }: ReplayWindow, entry: ReplayEntry) {
  const last = dates.length - 1;
  const [index, setIndex] = useState(entry.day ? dates.indexOf(entry.day) : last);
  const [period, setPeriod] = useState<ReplayPeriod>(entry.period);
  const [mode, setMode] = useState<ReplayMode>(stocks.length === 1 ? "stock" : "rank");
  const [span, setSpan] = useState<5 | 10 | 20>(10);
  const [selected, setSelected] = useState(entry.focus || stocks[0].symbol);
  const [peer, setPeer] = useState(stocks.find((s) => s.symbol !== selected)?.symbol ?? "");
  const [averages, setAverages] = useState(true);
  const [marks, setMarks] = useState(true);
  const [expanded, setExpanded] = useState(false);
  const [speed, setSpeed] = useState(1);
  const [playing, setPlaying] = useState(false);
  const [edit, setEdit] = useState(false);
  const [origin, setOrigin] = useState<number | null>(null);
  const practice = origin !== null;
  const exercise = practiceIndex(stocks, selected, index, period);
  const pause = () => setPlaying(false);

  function seek(at: number) {
    if (practice || !Number.isInteger(at)) return;
    pause();
    setIndex(Math.min(Math.max(at, 0), last));
  }
  function togglePlay() {
    if (practice || last < 1) return;
    if (index === last) setIndex(Math.max(0, Math.min(period + 6, last - 1)));
    setPlaying(!playing);
  }
  function choose(symbol: string) {
    if (practice || !stocks.some((stock) => stock.symbol === symbol)) return;
    pause();
    if (peer === symbol) setPeer(selected);
    setSelected(symbol);
  }
  function compare(symbol: string) {
    if (practice) return;
    pause();
    if (!peer) {
      setEdit(true);
      return;
    }
    if (symbol !== selected && stocks.some((stock) => stock.symbol === symbol)) setPeer(symbol);
    else if (mode === "duo") choose(peer);
    setMode("duo");
  }
  function start() {
    if (practice || exercise === null) return;
    pause();
    setExpanded(false);
    setOrigin(index);
    setIndex(exercise);
    setMode("rank");
  }
  function exit() {
    if (origin !== null) setIndex(origin);
    setOrigin(null);
  }
  function reveal() {
    if (practice) setIndex(Math.min(index + 1, last));
    setOrigin(null);
  }

  useEffect(() => {
    if (!playing) return;
    if (index >= last) {
      setPlaying(false);
      return;
    }
    const id = window.setTimeout(() => setIndex(index + 1), 1250 / speed);
    const hide = () => {
      if (document.hidden) setPlaying(false);
    };
    document.addEventListener("visibilitychange", hide);
    return () => {
      window.clearTimeout(id);
      document.removeEventListener("visibilitychange", hide);
    };
  }, [index, last, playing, speed]);

  useEffect(() => {
    function key(event: KeyboardEvent) {
      const el = event.target as HTMLElement | null;
      if (
        event.defaultPrevented ||
        composing(event) ||
        event.altKey ||
        el?.closest('input, textarea, select, [contenteditable="true"], [role="dialog"]') ||
        document.querySelector('[role="dialog"][data-state="open"]')
      )
        return;
      if (event.key === "Escape") {
        if (practice) exit();
        else if (expanded) setExpanded(false);
        else pause();
        return;
      }
      if (practice) return;
      if (event.key === "/" || ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k")) {
        pause();
        setEdit(true);
      } else if (event.ctrlKey || event.metaKey) return;
      else if (event.key === "ArrowLeft") seek(index - 1);
      else if (event.key === "ArrowRight") seek(index + 1);
      else if (event.code === "Space" && !el?.closest("button, a")) togglePlay();
      else if (event.key.toLowerCase() === "f") setExpanded(!expanded);
      else return;
      event.preventDefault();
    }
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  });

  function switchMode(next: ReplayMode) {
    if (practice) return;
    pause();
    if (next === "duo" && !peer) setEdit(true);
    else setMode(next);
  }
  return {
    index,
    last,
    period,
    setPeriod,
    mode,
    switchMode,
    span,
    setSpan,
    selected,
    peer,
    averages,
    setAverages,
    marks,
    setMarks,
    expanded,
    expand: setExpanded,
    speed,
    setSpeed,
    playing,
    togglePlay,
    practice,
    canPractice: exercise !== null,
    edit,
    setEdit,
    seek,
    pause,
    choose,
    compare,
    start,
    exit,
    reveal,
  };
}

export type ReplayControls = ReturnType<typeof useReplay>;
