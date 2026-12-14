import type { CaseRef, Fill } from "./journal";

export function sameRef(left?: CaseRef | null, right?: CaseRef | null) {
  return !!left && left.seq === right?.seq && left.review_seq === right.review_seq;
}

export function eligibleCases(fills: Fill[], target: Fill) {
  return fills
    .filter(
      (f) =>
        (f.book_id ?? "main") === (target.book_id ?? "main") &&
        (f.at < target.at || (f.at === target.at && f.seq < target.seq)) &&
        f.review_seq &&
        (f.success || f.mistake) &&
        (f.lesson?.trim() || f.note?.trim())
    )
    .sort(
      (a, b) =>
        Number(b.symbol === target.symbol) - Number(a.symbol === target.symbol) ||
        b.at.localeCompare(a.at) ||
        b.seq - a.seq
    );
}

export function resolveCase(index: Map<number, Fill>, target: Fill, ref?: CaseRef | null) {
  if (!ref) return null;
  const row = index.get(ref.seq);
  if (sameRef(target.case_ref, ref) && target.case_snapshot) {
    return {
      data: target.case_snapshot,
      state: !row ? "void" : ref.review_seq !== row.review_seq ? "changed" : "saved",
    } as const;
  }
  return row && row.review_seq === ref.review_seq ? ({ data: row, state: "draft" } as const) : null;
}
