import type { UniversalKlineBar } from "@/types/terminal";
type Bars = readonly Pick<UniversalKlineBar, "iso">[];
type Span = { from: number; to: number };

class Recent<T> {
  private readonly data = new Map<string, T>();
  get(key: string) {
    return this.data.get(key);
  }
  set(key: string, value: T) {
    this.data.delete(key);
    this.data.set(key, value);
    if (this.data.size > 80) this.data.delete(this.data.keys().next().value!);
  }
}

/** Owned by one open sheet in memory. A closed sheet is released when its undo expires. */
export class ReadingPosition {
  readonly scroll = new Recent<{ top: number; left: number; active?: string }>();
  private readonly charts = new Recent<Span & { anchor: string; index: number; follow: boolean }>();

  saveChart(key: string, bars: Bars, span: Span | null) {
    if (!key || !bars.length || !span || !Number.isFinite(span.from + span.to) || span.from >= span.to)
      return;
    const follow = span.to >= bars.length - 1;
    const index = Math.min(bars.length - 1, Math.max(0, Math.floor(span.to)));
    this.charts.set(key, { ...span, anchor: bars[index].iso, index, follow });
  }

  chart(key: string, bars: Bars): Span | null {
    const saved = this.charts.get(key);
    if (!saved || !bars.length) return null;
    const at = saved.follow ? bars.length - 1 : bars.findIndex((b) => b.iso === saved.anchor);
    if (at < 0) return null;
    const shift = at - saved.index;
    const from = saved.from + shift,
      to = saved.to + shift;
    return from >= bars.length || to < 0 ? null : { from, to };
  }
}
