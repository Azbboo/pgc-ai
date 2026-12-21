import { fmtPct } from "@/lib/formatters";
import type { IntelAuthorScorecardItem } from "@/types/terminal";

function ReturnCell({ label, value }: { label: string; value: number | null }) {
  return (
    <div>
      <dt className="text-[11px] text-ink2">{label}</dt>
      <dd
        className={
          "mt-1 font-mono-num " +
          (value == null ? "text-ink2" : value > 0 ? "text-up" : value < 0 ? "text-down" : "text-ink1")
        }
      >
        {value == null ? "待验证" : fmtPct(value)}
      </dd>
    </div>
  );
}

export function AuthorRecords({ records }: { records: IntelAuthorScorecardItem[] }) {
  return (
    <section className="space-y-2">
      <p className="px-1 text-[11px] leading-relaxed text-ink2">
        按平台和作者分别统计看多摘录。同日同股只计一次，按发帖日收盘价核对。缺少对应日收盘价的记录不计入胜率。
      </p>
      {!records.length && <p className="p-5 text-center text-ink2">保存剪报后可查看每位作者的记录。</p>}
      {records.map((sc) => (
        <article
          key={sc.platforms.join() + "|" + sc.author_name}
          className="space-y-3 rounded-subtle bg-subtle/60 p-3"
        >
          <header className="flex flex-wrap items-baseline gap-2">
            <b className="max-w-full break-words text-sm">{sc.author_name}</b>
            <span className="text-ink2">
              {sc.platforms.join(" / ")} · {sc.clip_count} 篇
            </span>
            <span className={"ml-auto " + (sc.tone === "warn" ? "text-purpleWarn" : "text-ink2")}>
              {sc.verdict}
            </span>
          </header>
          <dl className="grid grid-cols-3 gap-2">
            <ReturnCell label="3 日均涨跌" value={sc.avg_ret_3d_pct} />
            <ReturnCell label="5 日均涨跌" value={sc.avg_ret_5d_pct} />
            <div>
              <dt className="text-[11px] text-ink2">3 日上涨占比</dt>
              <dd className="mt-1 font-mono-num">
                {sc.win_rate_pct == null ? "待验证" : fmtPct(sc.win_rate_pct, 1, false)}
              </dd>
            </div>
          </dl>
          <footer className="flex flex-wrap justify-between text-[11px] text-ink2">
            <span>
              看多 {sc.bull_mentions} 次 · 已核对 {sc.evaluated_count} 个三日样本
            </span>
            {sc.crowded_trap_cnt > 0 && (
              <span className="text-purpleWarn">拥挤提示 {sc.crowded_trap_cnt} 次</span>
            )}
          </footer>
        </article>
      ))}
    </section>
  );
}
