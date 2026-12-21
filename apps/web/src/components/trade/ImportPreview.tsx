import type { ApiMappedFill } from "@pgc-ai/api-contract";
import { amount } from "./journal";
import type { Preview, Totals } from "./importTable";
import css from "./TradeDesk.module.css";

function Change({ before, after }: { before: Totals; after: Totals }) {
  return (
    <dl className="grid grid-cols-2 gap-2 rounded-subtle bg-subtle p-3 sm:grid-cols-4">
      {(
        [
          ["总笔数", "count"],
          ["持仓只数", "positions"],
          ["持仓成本", "cost"],
          ["已实现盈亏", "realized"],
        ] as const
      ).map(([label, key], i) => (
        <div key={key} className="space-y-1">
          <dt className="text-ink2">{label}</dt>
          <dd className="font-mono-num flex flex-wrap items-center gap-1">
            <span className="text-ink2">{i < 2 ? before[key] : amount(before[key])}</span>
            <span>→</span>
            <b>{i < 2 ? after[key] : amount(after[key])}</b>
          </dd>
        </div>
      ))}
    </dl>
  );
}

export function ImportPreview({
  check,
  rows,
  undo,
  revise,
}: {
  check: Preview;
  rows?: ApiMappedFill[];
  undo: boolean;
  revise: (selected: number[]) => void;
}) {
  const skip = check.lines.filter((line) => line.skipped).map((line) => line.row);
  const bad = check.lines.filter((line) => !line.skipped && line.issues.length);
  const missing = check.lines.filter((line) => !line.skipped && line.fill?.fee === null).length;
  const netFee = check.after?.missing ?? 0;
  return (
    <div className="space-y-3">
      {check.after && <Change before={check.before} after={check.after} />}
      {undo && (
        <p className="text-gold">
          将撤销这批仍有效的成交和对应自评，并重算持仓与盈亏。已单独撤销的记录保持原状。
        </p>
      )}
      {!undo && !!missing && (
        <p className="text-gold">
          本批有 {missing} 笔未填费用，相关盈亏按零费用估算。确认后账本共 {netFee || missing} 笔费用待核。
        </p>
      )}
      {check.problem && (
        <p role="alert" className="text-gold">
          {check.problem}
        </p>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <b>
          {undo ? "待撤销" : "待导入"} {check.count} 笔
        </b>
        {!!bad.length && (
          <button
            className="desk-button !text-optic"
            onClick={() => revise([...skip, ...bad.map((l) => l.row)])}
          >
            跳过 {bad.length} 笔问题记录
          </button>
        )}
        {!!skip.length && (
          <button className="desk-button" onClick={() => revise([])}>
            恢复已跳过的 {skip.length} 笔
          </button>
        )}
      </div>
      <div className={css.table}>
        <table className="whitespace-nowrap">
          <thead>
            <tr>
              <th>序号</th>
              <th>股票</th>
              <th>北京时间</th>
              <th>方向</th>
              <th>成交价</th>
              <th>股数</th>
              <th>费用</th>
              <th>核对结果</th>
              {!undo && <th>取舍</th>}
            </tr>
          </thead>
          <tbody>
            {check.lines.map(({ row, skipped, issues, fill }) => {
              const raw = rows?.[row - 1];
              return (
                <tr className={skipped ? "text-ink2" : ""} key={row}>
                  <td>{row}</td>
                  <td>
                    <b>{fill?.name ?? raw?.name}</b>
                    <div className="font-mono-num text-ink2">{fill?.symbol ?? (raw?.code || "—")}</div>
                  </td>
                  <td className="font-mono-num">{(fill?.at ?? raw?.at)?.replace("T", " ") || "—"}</td>
                  <td>{fill ? (fill.side === "buy" ? "买入" : "卖出") : raw?.side || "—"}</td>
                  <td className="font-mono-num">{fill?.price ?? (raw?.price || "—")}</td>
                  <td className="font-mono-num">{fill?.quantity ?? (raw?.quantity || "—")}</td>
                  <td className="font-mono-num">{fill?.fee ?? (raw?.fee || "未填")}</td>
                  <td
                    className={
                      "min-w-28 max-w-48 whitespace-normal " +
                      (issues.length && !skipped ? "text-gold" : "text-ink2")
                    }
                  >
                    {skipped ? "已跳过" : issues.length ? issues.join(" · ") : "通过"}
                    {fill?.reason && <p className="break-words">{fill.reason}</p>}
                  </td>
                  {!undo && (
                    <td>
                      <button
                        className="desk-button !text-optic"
                        aria-label={(skipped ? "恢复" : "跳过") + "第 " + row + " 笔"}
                        onClick={() => revise(skipped ? skip.filter((i) => i !== row) : [...skip, row])}
                      >
                        {skipped ? "恢复" : "跳过"}
                      </button>
                    </td>
                  )}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
