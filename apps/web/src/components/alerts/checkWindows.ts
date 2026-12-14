export type CheckInterval = [number, number];
type Range = { from: number; until: number; seen: boolean; slots: number };

/** Joining like buckets is for display only. The market can be closed between two buckets. */
export function checkWindows(intervals: CheckInterval[] | undefined, checks: string | undefined): Range[] {
  if (!intervals?.length || checks?.length !== intervals.length || /[^01]/.test(checks)) return [];
  const result: Range[] = [];
  for (let i = 0; i < intervals.length; i++) {
    const [from, until] = intervals[i];
    const prev = result.at(-1);
    const seen = checks[i] === "1";
    if (
      !Number.isSafeInteger(from) ||
      !Number.isSafeInteger(until) ||
      from < 0 ||
      until < from ||
      until > 8_640_000_000_000 ||
      (prev && from < prev.until)
    )
      return [];
    if (prev && from === prev.until && prev.seen === seen) {
      prev.slots++;
      prev.until = until;
    } else result.push({ from, until, seen, slots: 1 });
  }
  return result;
}
