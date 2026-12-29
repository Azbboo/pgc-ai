"use client";

import { EmptyState } from "@/components/shared/EmptyState";
import { InfoTip } from "@/components/shared/InfoTip";
import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { useMemo, useRef } from "react";
import { ChevronRight, X } from "lucide-react";
import { useSheetField } from "@/hooks/useSheetField";
import { thesisLabels, tradeTime, type Journal } from "./journal";
import { GrowthEvidence } from "./GrowthEvidence";
import {
  axes,
  executionLabels,
  growthProfile,
  samplesForContext,
  summarize,
  type Execution,
  type Judgment,
  type ProfileAxis,
  type ProfileSpan,
  type Round,
} from "./growthProfile";
import css from "./TradeDesk.module.css";
import styles from "./GrowthReport.module.css";

const criteria = Object.keys(executionLabels) as Execution[];
const categories = Object.keys(thesisLabels) as Judgment[];
const outcomes = { wins: "盈利", losses: "亏损", zero: "持平", unknown: "待核" } as const;
const statuses = Object.keys(outcomes) as (keyof typeof outcomes)[];
type Group = { name: string; rounds: Round[] };
type Props = { journal: Journal; review: (seq: number) => void };

function ExecutionBar({ group }: { group: ReturnType<typeof summarize> }) {
  return (
    <span className={styles.meter} aria-hidden>
      {criteria.map((k) => (
        <span key={k} data-kind={k} data-count={group.counts[k]} style={{ flexGrow: group.counts[k] }} />
      ))}
    </span>
  );
}

export function GrowthReport({ journal, review }: Props) {
  const key = "trade/growth/" + (journal.book_id || "main");
  const [axis, setAxis] = useSheetField<ProfileAxis>(key + "/axis", "entry");
  const [span, setSpan] = useSheetField<ProfileSpan>(key + "/days", 365);
  const [filter, setFilter] = useSheetField(key + "/filter", "");
  const evidence = useRef<HTMLElement>(null);
  const today = tradeTime().slice(0, 10);
  const data = useMemo(() => growthProfile(journal, axis, span, today), [journal, axis, span, today]);
  if (!data) return null;
  const n = data.rounds.length;
  const groups = new Map<string, Group>();
  const cells = criteria.map((code) => ({
    code,
    ...summarize(data.rounds.filter((r) => r.execution === code)),
  }));
  const research: Group[] = categories.map((c) => ({
    name: thesisLabels[c],
    rounds: data.rounds.filter((r) => r.thesis === c),
  }));
  research.push({ name: "判断待评", rounds: data.rounds.filter((r) => !r.thesis) });
  for (const group of data.scenes) groups.set(axis + group.name, group);
  for (const group of data.months) groups.set(group.name, group);
  for (const g of data.supported)
    groups.set("planned/" + axis + g.name, { name: g.name + " · 有事前记录且按计划", rounds: g.rounds });
  for (const group of data.repeated) groups.set(group.name, group);
  for (const group of research) groups.set(group.name, group);
  for (const g of data.recurring)
    groups.set("success/" + axis + g.name, { name: g.name + " · 成功案例", rounds: g.success });
  for (const cell of cells)
    for (const k of statuses)
      groups.set(cell.code + k, {
        name: executionLabels[cell.code] + " · " + outcomes[k],
        rounds: cell[k],
      });
  const group = groups.get(filter);
  const current = group?.rounds.length ? group : { name: "全部平仓记录", rounds: data.rounds };
  function pick(id: string) {
    setFilter(id);
    evidence.current?.focus({ preventScroll: true });
    evidence.current?.scrollIntoView({ block: "nearest", behavior: "instant" });
  }
  return (
    <section aria-label="个人能力画像" className={styles.profile}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className={css.segments} role="group" aria-label="画像时间范围">
          {([90, 365, 0] as const).map((d) => (
            <button
              key={d}
              aria-pressed={span === d}
              onClick={() => {
                setSpan(d);
                setFilter("");
              }}
            >
              {d ? "近 " + d + " 天" : "全部"}
            </button>
          ))}
        </div>
        <span className="font-mono-num text-ink2">
          {data.since && data.since + " 至 "}
          {!data.since && "截至 "}
          {today}
        </span>
      </div>
      <div className="flex items-center gap-1 text-ink2">
        <span className="font-mono-num">共 {n} 轮 · {data.stocks} 只股票</span>
        <InfoTip
          label="平仓统计口径"
          content={[
            "只用本账本的真实记录，按平仓日归集。首次买入到全部卖完算一轮。",
            `仍在持有的 ${data.ongoing} 轮不参与。`,
            data.opening > 0 && "期初带入的持仓缺少首次买入，已排除。",
            journal.adjustments?.some((a) => a.category === "cash") && "买卖盈亏不含分红与补扣。",
          ].filter(Boolean).join("\n")}
        />
      </div>
      {!n ? (
        <div role="status">
          <EmptyState title={span ? "所选时段暂无完整买卖" : "暂无完整买卖记录"} />
        </div>
      ) : (
        <>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="font-semibold">分场景看执行</h3>
            <PrecisionSelect
              variant="compact"
              aria-label="场景分组"
              value={axis}
              onChange={(nextValue) => {
                setAxis(nextValue as ProfileAxis);
                setFilter("");
              }}
              options={Object.entries(axes).map(([k, v]) => [k, "按" + v] as const)}
            />
          </div>
          <div className={styles.sceneList}>
            <div className={styles.legend}>
              {criteria.map((k) => (
                <span key={k}>
                  <i data-kind={k} />
                  {executionLabels[k]}
                </span>
              ))}
            </div>
            {data.scenes.map((g) => {
              const desc = criteria.map((c) => executionLabels[c] + " " + g.counts[c] + " 轮").join("，");
              return (
                <button
                  key={g.name}
                  className={styles.scene}
                  aria-pressed={filter === axis + g.name}
                  onClick={() => pick(axis + g.name)}
                  title={desc}
                >
                  <span>
                    {g.name}
                    <small className="font-mono-num text-ink2"> · {g.rounds.length} 轮</small>
                  </span>
                  <ExecutionBar group={g} />
                  <span className="sr-only">{desc}</span>
                  <span className="font-mono-num">
                    按计划 {g.counts.followed} · 计划外 {g.counts.unplanned}
                  </span>
                  <ChevronRight size={14} />
                </button>
              );
            })}
          </div>
          {data.scenes.some((g) => g.rounds.length < samplesForContext) && (
            <p className="text-gold">
              {n < samplesForContext ? "样本有限。" : ""}单个场景少于 {samplesForContext}{" "}
              轮时，只回看案例，不据此判断能力。
            </p>
          )}
          {!!data.supported.length && (
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="font-semibold">有事前记录且按计划</h3>
              {data.supported.map((g) => (
                <button
                  key={g.name}
                  className={styles.chip}
                  aria-pressed={filter === "planned/" + axis + g.name}
                  onClick={() => pick("planned/" + axis + g.name)}
                >
                  {g.name} · {g.rounds.length} / {g.judged} 轮
                </button>
              ))}
              <p className="w-full text-ink2">
                分母为执行评价完整的轮次。仅列评价完整至少 {samplesForContext} 轮且有按计划记录的场景。
              </p>
            </div>
          )}
          <div className={styles.patterns}>
            <section>
              <h3>重复出现的成功案例</h3>
              {data.recurring.length ? (
                data.recurring.map((g) => (
                  <button key={g.name} onClick={() => pick("success/" + axis + g.name)}>
                    {g.name}
                    <span>
                      {g.success.length} / {g.rounds.length} 轮
                    </span>
                  </button>
                ))
              ) : (
                <p>同一场景还没有两轮主动标记的成功案例。</p>
              )}
            </section>
            <section>
              <h3>反复标记的偏差</h3>
              {data.repeated.length ? (
                data.repeated.map((g) => (
                  <button key={g.key} onClick={() => pick(g.name)}>
                    {g.name}
                    <span>{g.rounds.length} 轮</span>
                  </button>
                ))
              ) : (
                <p>尚未在两轮以上标记同一种偏差。</p>
              )}
            </section>
          </div>
          <div className="flex flex-wrap items-center gap-1">
            <h3 className="mr-2 font-semibold">原判断</h3>
            {research
              .filter((g) => g.rounds.length)
              .map((g) => (
                <button
                  key={g.name}
                  className={styles.chip}
                  aria-pressed={filter === g.name}
                  onClick={() => pick(g.name)}
                >
                  {g.name} {g.rounds.length}
                </button>
              ))}
          </div>
          <div className={styles.grid}>
            <h3 className="font-semibold">执行与结果</h3>
            {statuses.map((k) => (
              <span className="text-ink2" key={k}>
                {outcomes[k]}
              </span>
            ))}
            {cells.map((cell) => (
              <div key={cell.code} className="contents">
                <span>{executionLabels[cell.code]}</span>
                {statuses.map((k) => (
                  <button
                    className="font-mono-num"
                    key={k}
                    disabled={!cell[k].length}
                    aria-label={
                      executionLabels[cell.code] + "，" + outcomes[k] + " " + cell[k].length + " 轮"
                    }
                    aria-pressed={filter === cell.code + k}
                    onClick={() => pick(cell.code + k)}
                  >
                    {cell[k].length || "—"}
                  </button>
                ))}
              </div>
            ))}
          </div>
          {!!data.unknown.length && (
            <p className="text-gold">
              有 {data.unknown.length} 轮缺少费用或已实现盈亏，只计行为，净盈亏待核。
            </p>
          )}
          {data.months.length > 1 && (
            <details>
              <summary className="cursor-pointer py-1 text-optic">
                逐月对照 · {data.months.length} 个有平仓的月份
              </summary>
              {data.months.map((m) => (
                <button className={styles.scene} key={m.name} onClick={() => pick(m.name)}>
                  <span className="font-mono-num">
                    {m.name} · {m.rounds.length} 轮
                  </span>
                  <ExecutionBar group={m} />
                  <span className="font-mono-num">
                    按计划 {m.counts.followed} · 计划外 {m.counts.unplanned}
                  </span>
                  <ChevronRight size={14} />
                </button>
              ))}
            </details>
          )}
          <details className="text-ink2">
            <summary className="cursor-pointer py-1">如何计算与核对</summary>
            <p>
              采用当前有效的成交流水及本人最新自评。原判断取每轮最后一次明确评价。成功和错题可同时存在，同一种偏差一轮只计一次。
            </p>
            <p>
              一轮内有计划外操作优先归为计划外，其次是依据新信息调整。只有每笔都标记按计划、首笔有事前计划且所有关联版本早于对应成交，才计入有事前记录。
            </p>
            <p>
              开仓时段按北京时间，计划分组取首次买入时关联的版本，持有天数按自然日。净盈亏逐笔汇总已实现值。个人标记和已实现盈亏都不代表未来表现。
            </p>
            <p>仅在当前页面计算，不向副驾驶提交画像。</p>
          </details>
          <section ref={evidence} tabIndex={-1} aria-label="画像依据" className={styles.evidence}>
            <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
              <h3 aria-live="polite" className="font-semibold">
                {current.name} · {current.rounds.length} 轮
              </h3>
              {filter && (
                <button className="desk-button" onClick={() => setFilter("")}>
                  显示全部
                  <X size={12} />
                </button>
              )}
            </div>
            <GrowthEvidence key={filter + span} rounds={current.rounds} review={review} />
          </section>
        </>
      )}
    </section>
  );
}
