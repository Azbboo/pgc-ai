import type { ApiPreparationItem } from "@pgc-ai/api-contract";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import type { Plan } from "./journal";
import { levels } from "./planModel";
import css from "./ClosePreparation.module.css";

const valid = (value?: number | null): value is number =>
  typeof value === "number" && Number.isFinite(value) && value > 0;
const price = (value: number) =>
  fmtPrice(value, Math.abs(value * 100 - Math.round(value * 100)) > 0.00001 ? 4 : 2);

/** A common scale for real plan levels only. No artificial floor when a level is missing. */
export function priceScale(close: number, plan?: Plan) {
  if (!plan || !valid(close)) return;
  const marks = levels.map((k) => plan[k]).filter(valid);
  if (!marks.length) return;
  const min = Math.min(close, ...marks),
    max = Math.max(close, ...marks);
  const left = (value: number) => (max === min ? 50 : 2 + 96 * ((value - min) / (max - min)));
  return { min, max, left };
}

export function CloseComparison({
  day,
  historical,
  item,
  plan,
}: {
  day: string | null;
  historical: boolean;
  item: ApiPreparationItem;
  plan?: Plan;
}) {
  const { close, change_pct: change } = item;
  if (!valid(close) || !day) return <p className="my-2 text-gold">对应日收盘价暂缺，无法比较价位</p>;
  const scale = priceScale(close, plan);
  const low = plan?.low,
    high = plan?.high,
    stop = plan?.stop,
    target = plan?.target;
  const range = valid(low) && valid(high) && high >= low;
  const direction =
    change != null && change > 0 ? "text-up" : change != null && change < 0 ? "text-down" : "";
  return (
    <div className={css.quote}>
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <b className="font-mono-num text-xl">{price(close)}</b>
        {change != null && <span className={"font-mono-num text-sm " + direction}>{fmtPct(change)}</span>}
        <span className="ml-auto text-ink2">
          <time>{day}</time> {historical ? "历史收盘" : "收盘"}
        </span>
      </div>
      {scale && (
        <div>
          <div className={css.scale} aria-hidden>
            {range && (
              <span
                className={css.band}
                style={{ left: scale.left(low) + "%", width: scale.left(high) - scale.left(low) + "%" }}
              />
            )}
            {valid(stop) && <i style={{ left: scale.left(stop) + "%", background: "var(--gold)" }} />}
            {valid(target) && <i style={{ left: scale.left(target) + "%", background: "var(--ink-2)" }} />}
            <b style={{ left: scale.left(close) + "%" }} />
          </div>
          <div className="font-mono-num flex flex-wrap items-center justify-between gap-x-3 gap-y-2">
            {valid(stop) && <span className="text-gold">防守 {price(stop)}</span>}
            {range && (
              <span className="text-optic">
                观察 {price(low)}
                {low !== high && " – " + price(high)}
              </span>
            )}
            {valid(target) && <span className="text-ink2">目标 {price(target)}</span>}
          </div>
        </div>
      )}
      {plan?.book && <p className="mt-2 break-words text-ink2">原失效条件　{plan.book.terms.invalidation}</p>}
    </div>
  );
}
