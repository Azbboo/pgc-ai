import type { ApiTarget, ApiWindow } from "@pgc-ai/api-contract";
import { fmtPct } from "@/lib/formatters";
import { fmtUsd } from "@/lib/usOptionsHelpers";
import { tone } from "./links";
import css from "./StockResearch.module.css";

export function WindowFacts({ sample }: { sample: ApiWindow }) {
  const { prior_day, prior, reaction_day, after, before_options: start, after_options: end, pct } = sample;
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-x-6 gap-y-2">
        <div>
          <p className={css.caption}>前收 · {prior_day}</p>
          <b className="font-mono-num text-base">{fmtUsd(prior)}</b>
        </div>
        <div>
          <p className={css.caption}>核对 · {reaction_day}</p>
          <b className="font-mono-num text-base">{!sample.settled ? "待收盘" : fmtUsd(after)}</b>
        </div>
        {pct != null && <strong className={"font-mono-num text-lg " + tone(pct)}>{fmtPct(pct)}</strong>}
      </div>
      {(!prior || (!after && sample.settled)) && (
        <p className="text-ink2">缺少对应美东交易日的正股收盘价。</p>
      )}
      {sample.session === "during" && <p className="text-gold">盘中披露。当日涨跌含披露前走势。</p>}
      {!start ? (
        <p className="text-ink2">缺少前收平值合约的双边报价，暂不估计期权定价。</p>
      ) : (
        <div className="space-y-2">
          <p className="font-mono-num text-ink2">
            {start.expiration} 到期 · 行权价 {fmtUsd(start.strike)}
          </p>
          <p>
            前收跨式成本{" "}
            <span className="font-mono-num">
              {fmtUsd(start.call_mid)} + {fmtUsd(start.put_mid)}
            </span>
            <span className="ml-2 font-mono-num text-gold">占正股 {start.premium_pct.toFixed(2)}%</span>
          </p>
          <p>
            隐含波动率{" "}
            <span className="font-mono-num">
              {start.iv_pct == null ? "缺值" : start.iv_pct.toFixed(2) + "%"}
              {" → "}
              {end?.iv_pct == null ? "待核" : end.iv_pct.toFixed(2) + "%"}
            </span>
          </p>
          <p className={css.caption}>
            前收最近平值、覆盖验证日的近月合约。看涨与看跌均取买卖中间价，成本比例仅供参照。后续沿用同一对合约核对。
          </p>
        </div>
      )}
      <p className={css.caption}>对比当地相邻交易日收盘，未扣费用，未剥离其他事件和公司行为的影响。</p>
    </div>
  );
}

export function DomesticResponse({ value }: { value: ApiTarget }) {
  if (!value.day) return <p className="text-ink2">该年度交易日历待核对。</p>;
  return (
    <div className="space-y-1">
      <p className={css.caption}>
        北京时间 <span className="font-mono-num">{value.day}</span>
        {value.retrospective === true ? " · 事后补记" : value.retrospective === false ? " · 竞价前记录" : ""}
      </p>
      {value.status === "closed" ? (
        <div className="flex flex-wrap gap-x-4 gap-y-1">
          <span>
            开盘 <b className={"font-mono-num " + tone(value.open_pct)}>{fmtPct(value.open_pct)}</b>
          </span>
          <span>
            收盘 <b className={"font-mono-num " + tone(value.close_pct)}>{fmtPct(value.close_pct)}</b>
          </span>
          {value.close != null && (
            <span className="font-mono-num text-ink2">{value.close.toFixed(2)} 元</span>
          )}
        </div>
      ) : (
        <p className="text-ink2">
          {value.status === "pending" ? "尚未到收盘核对时间。" : "当日有效收盘样本不足，暂不判断。"}
        </p>
      )}
    </div>
  );
}
