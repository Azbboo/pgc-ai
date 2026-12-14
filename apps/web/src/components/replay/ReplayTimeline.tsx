import { useMemo, useState } from "react";
import { Pause, Play, SkipBack, SkipForward, LockKeyhole } from "lucide-react";
import { timelineDays, type ReplayWindow } from "./model";
import type { ReplayControls } from "./useReplay";

export function ReplayTimeline({ dates, stocks, c }: ReplayWindow & { c: ReplayControls }) {
  const [hover, setHover] = useState<number | null>(null);
  const days = useMemo(() => timelineDays({ dates, stocks }, c.index), [dates, stocks, c.index]);
  const current = !c.practice && hover !== null ? days[hover] : null;
  const skip = Math.max(1, Math.ceil(days.length / 7));

  return (
    <footer className="rp-timeline" aria-label="历史时间轴">
      {c.practice ? (
        <div className="rp-locked">
          <LockKeyhole size={16} />
          已隐藏后续行情
        </div>
      ) : (
        <>
          <div className="rp-playback">
            <button
              className="rp-icon"
              aria-label="上一个交易日"
              disabled={!c.index}
              onClick={() => c.seek(c.index - 1)}
            >
              <SkipBack size={15} />
            </button>
            <button
              className="rp-play"
              title="空格键播放或暂停"
              aria-label={c.playing ? "暂停回放" : "播放回放"}
              disabled={!c.last}
              onClick={c.togglePlay}
            >
              {c.playing ? <Pause size={16} fill="currentColor" /> : <Play size={16} fill="currentColor" />}
            </button>
            <button
              className="rp-icon"
              aria-label="下一个交易日"
              disabled={c.index === c.last}
              onClick={() => c.seek(c.index + 1)}
            >
              <SkipForward size={15} />
            </button>
            <button
              className="rp-icon rp-num rp-speed"
              title="切换播放速度"
              aria-label={"播放速度 " + c.speed + " 倍"}
              onClick={() => c.setSpeed(c.speed === 4 ? 0.5 : c.speed * 2)}
            >
              {c.speed}×
            </button>
          </div>
          <div
            className="rp-strip"
            onPointerLeave={() => setHover(null)}
            onPointerMove={(e) => {
              const rect = e.currentTarget.getBoundingClientRect();
              if (rect.width)
                setHover(
                  Math.max(
                    0,
                    Math.min(c.last, Math.floor((days.length * (e.clientX - rect.left)) / rect.width))
                  )
                );
            }}
          >
            {days.map(({ day, counts }, i) => (
              <div
                aria-hidden
                key={day}
                className="rp-stick"
                data-active={c.index === i}
                data-hover={hover === i}
              >
                {counts && counts.missing < stocks.length ? (
                  <>
                    <i style={{ height: (counts.up * 46) / stocks.length + "%" }} />
                    <i style={{ height: (counts.down * 46) / stocks.length + "%" }} />
                  </>
                ) : (
                  <span>·</span>
                )}
                {(i === c.last || (i % skip === 0 && c.last - i >= skip * 0.7)) && (
                  <time>{day.slice(5).replace("-", "/")}</time>
                )}
              </div>
            ))}
            <input
              type="range"
              min={0}
              max={c.last}
              step={1}
              value={c.index}
              aria-label="选择回放交易日"
              onPointerDown={c.pause}
              aria-valuetext={dates[c.index]}
              onChange={(e) => c.seek(Number(e.currentTarget.value))}
              style={{ width: 100 - 100 / days.length + "%" }}
            />
            {current && (
              <div
                className="rp-strip-tip"
                style={{
                  left: "clamp(84px," + (((hover ?? 0) + 0.5) * 100) / days.length + "%,100% - 84px)",
                }}
              >
                <time>{current.day}</time>
                {current.counts ? (
                  <>
                    <span className="text-up">{current.counts.up} 涨</span>
                    <span className="text-down">{current.counts.down} 跌</span>
                    {!!current.counts.missing && <span>{current.counts.missing} 缺</span>}
                  </>
                ) : (
                  <span>拖动到这一天</span>
                )}
              </div>
            )}
          </div>
        </>
      )}
      <button className="rp-clock" disabled={c.practice || c.index === c.last} onClick={() => c.seek(c.last)}>
        <span>{c.practice ? "判断日" : c.index === c.last ? "区间末日" : "回到末日 ↗"}</span>
        <time>{dates[c.index].replaceAll("-", ".")}</time>
      </button>
    </footer>
  );
}
