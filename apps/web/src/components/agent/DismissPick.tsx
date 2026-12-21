"use client";

import { useState } from "react";

export function DismissPick({ busy, dismiss }: { busy: boolean; dismiss: () => void }) {
  const [open, setOpen] = useState(false);
  return open ? (
    <div className="w-full rounded-subtle bg-gold/10 p-3 text-xs leading-5">
      <p>隐藏这只股票当日的研究候选，并移出当日自动加入的自选和待核对列表。保留手动分组和已确认的计划。</p>
      <p className="text-ink2">之后可从建议记录恢复显示，恢复时需重新加入列表。</p>
      <div className="mt-1 flex justify-end gap-1">
        <button type="button" disabled={busy} className="desk-button" onClick={() => setOpen(false)}>
          取消
        </button>
        <button type="button" disabled={busy} className="desk-button !text-gold" onClick={dismiss}>
          {busy ? "处理中…" : "确认忽略"}
        </button>
      </div>
    </div>
  ) : (
    <button type="button" disabled={busy} className="desk-button ml-auto" onClick={() => setOpen(true)}>
      忽略当日候选
    </button>
  );
}
