"use client";

import { ArrowRight } from "lucide-react";
import type { ApiSignalReview, ApiSignalResult } from "@pgc-ai/api-contract";
import { fmtPct } from "@/lib/formatters";
import { checkTime } from "@/components/research/notebookModel";
import { changeTone, goals, groups, ratios, resultLabel, spread, type Group } from "./signalModel";
import { OutcomeBands } from "./OutcomeBands";
import css from "./SignalReview.module.css";

export function Verdict({ verdict }: Pick<ApiSignalResult, "verdict">) {
  const color = {
    new: "bg-optic/10 text-optic",
    hit: "bg-up/10 text-up",
    below: "bg-subtle text-ink2",
    missing: "bg-gold/10 text-gold",
    missed: "border border-hairline text-ink2",
  }[verdict];
  return <span className={css.verdict + " " + color}>{resultLabel[verdict]}</span>;
}

function Rate({ label, value, count, total }: {
  label: string; value: string; count?: number | null; total: number;
}) {
  return (
    <div>
      <dt>{label}</dt>
      <dd>{value}</dd>
      {total > 0 && count != null && Number.isFinite(count) && (
        <div className={css.track} aria-hidden>
          <i style={{ width: Math.max(0, Math.min(100, count / total * 100)) + "%" }} />
        </div>
      )}
    </div>
  );
}

export function Measurement({
  data, choose, band,
}: {
  data: ApiSignalReview;
  choose: (group: Group) => void;
  band: (n: number | null) => void;
}) {
  const { hit, below, rated, coverage, universeHits } = ratios(data);
  const pending = data.mode === "new";
  const alpha = spread(data.mean_pct, data.market_mean_pct);
  return (
    <section className={"panel-card " + css.measurement} aria-label="信号核验统计">
      <header className={css.period}>
        <div>
          信号日 <time>{data.signal_day ?? "待核"}</time>
          {data.stage && <span>{data.stage}</span>}
          {!pending && <><ArrowRight size={13} />核验日 <time>{data.day}</time></>}
        </div>
        <details className={css.method}>
          <summary>计算口径与留档时间{pending ? "" : " · " + rated + " 只可评"}</summary>
          <div>
            <p>
              信号留档 <time>{checkTime(data.published_at ?? null)}</time>
              {data.settled_at && (
                <>
                  　核验留档 <time>{checkTime(data.settled_at)}</time>
                </>
              )}{" "}
              · 北京时间
            </p>
            <p>
              只取当日生效的策略及其原始跟踪名单，每条策略最多 12
              只。合并同一股票后等权统计。排序降权或暂停进入核心的原始信号仍可查。
            </p>
            {pending ? (
              <p>只列信号日已知的内容。到期后，切换到相应核验日查看结果。</p>
            ) : (
              <>
                <p>
                  对照信号日已验证、有效成交且有前收价的股票。使用其后连续 {data.horizon}{" "}
                  个交易日的收盘价与当日前收价比值连乘。缺价、缺档或停牌不计涨跌，按样本实际留存范围核验。
                </p>
                <p>
                  达标按「{goals[data.target]}」判断。达标率与未达标率以可评入选股为分母，本组未达标率{" "}
                  <b>{below}</b>。覆盖率是选中达标股占全部可比达标股的比例。未选达标只作对照。
                </p>
                <p>这是信号后的价格变化。未模拟成交，不含费用或滑点，与个人账户分开。</p>
              </>
            )}
          </div>
        </details>
      </header>
      {!pending && (
        <div className={css.totals}>
          <div className={css.numbers}>
            <dl>
              <Rate label="入选达标率" value={hit} count={data.hit} total={rated} />
              <Rate label="达标股覆盖率" value={coverage} count={data.hit} total={universeHits} />
              <div>
                <dt>入选平均涨跌</dt>
                <dd className={changeTone(data.mean_pct)}>{data.mean_pct == null ? "—" : fmtPct(data.mean_pct)}</dd>
                {alpha != null && (
                  <span className={"font-mono-num rounded px-1 py-0.5 text-[11px] " + changeTone(alpha) +
                    (alpha > 0 ? " bg-up/10" : alpha < 0 ? " bg-down/10" : " bg-subtle")}>
                    超额 {fmtPct(alpha)}
                  </span>
                )}
              </div>
              <div>
                <dt>同期可比平均</dt>
                <dd className={changeTone(data.market_mean_pct)}>
                  {data.market_mean_pct == null ? "—" : fmtPct(data.market_mean_pct)}
                </dd>
              </div>
            </dl>
            {data.missed != null && data.comparable != null && data.hit != null ? (
              <p>
                起始 <b>{data.universe ?? "—"}</b> 只 · 可比 <b>{data.comparable}</b> 只 · 达标 <b>{universeHits}</b> 只中，
                选中 <b>{data.hit}</b> / 未选 <b>{data.missed}</b>
              </p>
            ) : (
              <p>
                {data.state === "gap" ? "缺少连续留档。" : "未留存完整的同期对照范围。"}
                暂不计算覆盖率和漏选数。
              </p>
            )}
          </div>
          <OutcomeBands data={data} choose={band} />
        </div>
      )}
      {!pending && (
        <div className={css.groups} role="group" aria-label="按核验结果筛选">
          {(Object.keys(groups) as Group[]).map((group) => {
            const value = data[group];
            return (
              <button
                key={group}
                onClick={() => choose(group)}
                aria-pressed={data.group === group && data.band == null}
                disabled={value == null}
              >
                {groups[group]}
                <b>{value ?? "—"}</b>
              </button>
            );
          })}
          {data.band != null && (
            <button className="!text-optic" onClick={() => band(null)}>
              清除涨跌筛选
            </button>
          )}
        </div>
      )}
    </section>
  );
}
