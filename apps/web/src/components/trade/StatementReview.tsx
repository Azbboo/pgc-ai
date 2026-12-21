import { amount, type Posting } from "./journal";
import { describePosting, kinds, type Metrics, type Preview } from "./statement";

const columns = { quantity: "剩余股数", cost: "持仓总成本", realized: "已实现盈亏", cash_income: "分红净额" };
export function PostingLine({ item }: { item: Posting }) {
  return (
    <div className="min-w-0 flex-1 break-words leading-5">
      <div className="flex flex-wrap items-baseline gap-x-2">
        <b>{item.name}</b>
        <span className="font-mono-num text-ink2">{item.symbol.split(".")[0]}</span>
        <span className="text-optic">{kinds[item.category]}</span>
      </div>
      <time className="font-mono-num block text-ink2">{item.at.replace("T", " ")}</time>
      <p className="font-mono-num">{describePosting(item)}</p>
      {item.note && <p className="text-ink2">{item.note}</p>}
    </div>
  );
}

export function StatementReview({ value, reversing }: { value: Preview; reversing: boolean }) {
  return (
    <div className="space-y-3">
      <div className="rounded-subtle bg-optic/10 p-3">
        <p className="mb-1 text-ink2">{reversing ? "本次撤销" : "本次记录"}</p>
        <PostingLine item={value.item} />
      </div>
      <p>按时间重算这只股票截至目前的记录</p>
      <div className="space-y-1 rounded-subtle bg-subtle p-3 leading-6">
        <div className="grid grid-cols-[1fr_1.2fr_1.2fr] text-right text-ink2">
          <span />
          <span>原记录</span>
          <span>确认后</span>
        </div>
        {(Object.keys(columns) as (keyof Metrics)[]).map((key) => {
          const digits = key === "quantity" ? 0 : 2;
          return (
            <div key={key} className="grid grid-cols-[1fr_1.2fr_1.2fr] gap-1">
              <span className="text-ink2">{columns[key]}</span>
              <span className="font-mono-num break-all text-right">
                {amount(value.before[key], false, digits)}
              </span>
              <b
                className={
                  "font-mono-num break-all text-right font-medium " +
                  (value.before[key] !== value.after[key] ? "text-optic" : "")
                }
              >
                {amount(value.after[key], false, digits)}
              </b>
            </div>
          );
        })}
      </div>
      <p className="text-ink2">
        金额为人民币。保留原成交，分红与补扣单列。{reversing && "确认后保留撤销记录。"}
      </p>
    </div>
  );
}
