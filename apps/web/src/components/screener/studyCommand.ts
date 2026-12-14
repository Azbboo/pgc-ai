import { nextSession } from "@/lib/domesticSession";
import {
  invalid,
  studyHorizon,
  lowerBound,
  metrics,
  normalizeStudy,
  numeric,
  parseField,
  parseStudy,
  type Block,
  type Clause,
  type Field,
  type Study,
} from "./studyModel";

function known(label: string): Field {
  const field = parseField(label);
  if (!field) throw new Error("未识别「" + label.slice(0, 24) + "」，请查看可用字段。");
  return field;
}

/** Match only whole phrases, so a dangling qualifier can't turn into a broader screen. */
function controls(text: string, next: Study) {
  const used = new Set<keyof Study>();
  function set<K extends keyof Study>(field: K, value: Study[K]) {
    if (used.has(field)) throw new Error("同一个实验参数只需指定一次。");
    used.add(field);
    next[field] = value;
  }
  return text
    .split(",")
    .filter((part) => {
      if (!part) throw new Error("有一项条件是空的，请补全或删去多余的逗号。");
      const rank = part.match(/^(?:每日)?按(.+?)(降序|升序|从高到低|从低到高)(?:排列|排序)?$/);
      const limit = part.match(/^每(?:个交易日|天|日)(?:取|选|保留)前?(\d+)只$/);
      const cost = part.match(/^(?:双边)?总成本(?:为)?(\d+)个?基点$/);
      const period = part.match(/^观察(?:随后)?(\d+)(?:个?交易)?日$/);
      const span = part.match(/^最?近(\d+)个?交易日$/);
      if (rank) {
        set("rank", known(rank[1]));
        set("descending", rank[2] === "降序" || rank[2] === "从高到低");
      } else if (limit) set("daily_limit", Number(limit[1]));
      else if (cost) set("cost_bps", Number(cost[1]));
      else if (period) set("horizon", studyHorizon(Number(period[1])));
      else if (span) {
        const count = Number(span[1]);
        if (count < 1 || count > 60) throw new Error("可验证 1 至 60 个交易日。");
        let start = next.end;
        for (let i = 1; i < count; i++) start = nextSession(start, -1) ?? "";
        set("start", start);
      } else return true;
      return false;
    })
    .join(",");
}

function revise(clauses: Clause[], field: Field, side: string, value?: string): Clause[] {
  const matches = clauses.filter((c) => c.field === field && (!side || lowerBound(c) === (side === "下限")));
  if (!matches.length) throw new Error("组内找不到" + metrics[field][0] + side + "，可用「再加」增加条件。");
  let replacement: Clause[] = [];
  if (value) {
    const parsed = numeric(field, value);
    if (parsed && !parsed.rest) replacement = [{ ...matches[0], value: parsed.value }];
    else {
      const groups = parseStudy(metrics[field][0] + value);
      const list = groups[0].clauses;
      if (
        groups.length !== 1 ||
        list.length > 2 ||
        list.some((c) => c.field !== field) ||
        /(?:[,、和且并或;]|同时|以及|而且)/.test(value)
      ) {
        throw new Error("修改数值时请只填写一个比较条件或区间。");
      }
      replacement = list;
    }
    if (side && (replacement.length !== 1 || lowerBound(replacement[0]) !== (side === "下限"))) {
      throw new Error("比较方向与指定的" + side + "不符。");
    }
  }
  const isRange = matches.length === 2 && lowerBound(matches[0]) !== lowerBound(matches[1]);
  if (matches.length > 1 && !(isRange && (replacement.length === 2 || !value))) {
    throw new Error("有多项同名条件，请指定上限或下限，或直接编辑对应行。");
  }
  const revised = clauses.flatMap((c) => (c === matches[0] ? replacement : matches.includes(c) ? [] : [c]));
  if (!revised.length) throw new Error("每组至少保留一项条件。");
  return revised;
}

function change(text: string, blocks: Block[]) {
  const group = text.match(/^第([一二三四1-4])组/);
  const command = text.replace(/^第[一二三四1-4]组/, "");
  const add = command.match(/^(?:再加上?|增加|新增|加上|添加)(?:一个)?(?:条件)?(.+)$/);
  const remove = command.match(/^(?:删除|去掉|移除)(.+?)(上限|下限)?$/);
  const update = command.match(/^(?:把|将)?(.+?)(上限|下限)?(?:修改为|调整为|改为|改成)(.+)$/);
  if (!add && !remove && !update) return parseStudy(text);
  if (!group && blocks.length > 1)
    throw new Error("当前有多个分组，请先指定组别，如「第二组再加量比大于1」。");
  const index = group ? "一二三四1234".indexOf(group[1]) % 4 : 0;
  if (!blocks[index]) throw new Error("找不到这一组，请核对组别。");
  const current = blocks[index].clauses;
  let clauses: Clause[];
  if (add) {
    const additions = parseStudy(add[1]);
    if (additions.length !== 1) throw new Error("追加条件时请指定一组同时满足的条件。");
    clauses = [...current, ...additions[0].clauses];
  } else {
    const selected = remove ?? update!;
    clauses = revise(current, known(selected[1]), selected[2], selected[3]);
  }
  return blocks.map((block, i) => (i === index ? { clauses } : block));
}

/** One atomic edit. Replacing the visual query and changing only parameters are distinct actions. */
export function applyStudy(text: string, spec: Study, days: string[]): Study {
  const clean = normalizeStudy(text)
    .replace(/^请(?:帮我)?/, "")
    .replace(/[。.]$/, "");
  const next = { ...spec };
  const filter = controls(clean, next);
  if (filter) next.groups = change(filter, spec.groups);
  const issue = invalid(next, days);
  if (issue) throw new Error(issue);
  return next;
}
