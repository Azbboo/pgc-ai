import { PlanReminder } from "@/components/alerts/PlanReminder";
import type { Plan } from "@/components/trade/journal";
import { PlanButton } from "@/components/trade/PlanDialog";
import { resultLabel } from "@/components/trade/planModel";
import { asPlan, initialLevels, type Item, type Levels, type Save } from "./model";
import css from "./Plan.module.css";

const fields = [
  ["low", "观察下沿"], ["high", "观察上沿"], ["stop", "防守止损"], ["target", "目标价"], ["planned_pct", "仓位%"],
] as const;

export function TodayPlanLevelEditor({ row, activePlan, draft, edit, save, busy }: {
  row: Item; activePlan?: Plan; draft: Levels | null; edit: (draft: Levels | null) => void; save: Save; busy: boolean;
}) {
  const plan = activePlan ?? asPlan(row);
  const pick_id = row.ai_pick_id;
  if (plan.book) {
    const { terms, checks } = plan.book;
    const main = terms.scenarios[terms.primary];
    const review = checks[String(terms.primary)];
    return (
      <div className={css.formal}>
        <div>
          <strong>跟踪情景 · {main.label}</strong>　{terms.goal}
          <p>失效条件　{terms.invalidation}</p>
          <p>核验　{main.conditions.map((c, i) =>
            c + "（" + (review?.results[i] ? resultLabel[review.results[i]] : "待核验") + "）").join(" · ")}</p>
        </div>
        <PlanReminder plan={plan} />
        <PlanButton plan={plan} intent="check">逐项核验</PlanButton>
        <PlanButton plan={plan} intent="archive">归档预案</PlanButton>
      </div>
    );
  }
  if (row.tier === "ai_pending") {
    return <div className={css.formal}>
      <p>{row.note || "候选待确认"}</p>
      <button className={css.primary} disabled={busy || !pick_id} onClick={() => pick_id && save({
        kind: "decision", symbol: row.symbol, body: { decision: "confirm", pick_id },
      })}>保留观察</button>
      <button disabled={busy || !pick_id} onClick={() => pick_id && save({
        kind: "decision", symbol: row.symbol, body: { decision: "dismiss", pick_id },
      })}>忽略候选</button>
    </div>;
  }
  if (row.needs_rejoin || (row.tier === "watch" && !row.watch_version)) {
    return <div className={css.formal}>
      <p>已结案或已忽略，原记录保留</p>
      <button type="button" className={css.primary} disabled={busy} onClick={async () => {
        if (await save({ kind: "add", body: { symbols: [row.symbol], origin_tag: row.origin_label } })) edit(null);
      }}>重新加入观察</button>
    </div>;
  }
  // Only submit the edited fields. A note must not overwrite a trailing stop updated elsewhere.
  const values = { ...initialLevels(row), ...draft };
  // Capture the version on the first keystroke and keep it through background refreshes.
  const version = draft?.expected_version ?? row.watch_version;
  const update = (patch: Levels) => {
    if (!version) return;
    const next = { ...draft, ...patch, expected_version: version };
    if (next.planned_pct === (row.planned_pct ?? null)) delete next.planned_pct;
    edit(Object.keys(next).length === 1 ? null : next);
  };
  return (
    <form className={css.editor} onSubmit={async (e) => {
      e.preventDefault();
      if (draft && version && await save({
        kind: "levels", symbol: row.symbol, body: { ...draft, expected_version: version },
      })) edit(null);
    }}>
      {fields.map(([field, title]) => <label key={field} data-level={field}>
        {title}
        <input type="number" inputMode="decimal" placeholder="—" disabled={busy}
          min={field === "planned_pct" ? 0 : 0.01} max={field === "planned_pct" ? 100 : 999999}
          step={field === "planned_pct" && draft?.planned_pct !== undefined ? 1 : "any"}
          value={values[field] ?? ""}
          onChange={(e) => update({ [field]: e.target.value === "" ? null : e.target.valueAsNumber })}/>
      </label>)}
      <label className={css.note}>一句话逻辑
        <input value={values.note ?? ""} disabled={busy} maxLength={500} placeholder="写下关注理由或等待条件"
          onChange={(e) => update({ note: e.target.value })} />
      </label>
      {draft && version !== row.watch_version
        ? <button type="button" className={css.primary} onClick={() => edit(null)}>已变化，重读价位</button>
        : <button className={css.primary} disabled={busy || !draft || !version}>保存价位</button>}
    </form>
  );
}
