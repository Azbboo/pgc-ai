"use client";

import type { ApiCycleWeek as Week, ApiMemberCycles } from "@pgc-ai/api-contract";
import { useQuery } from "@tanstack/react-query";
import { BellRing, BookOpenCheck, Clock3, RefreshCw, ScanSearch, UsersRound } from "lucide-react";
import { useState, type ReactNode } from "react";
import { adminApi } from "@/lib/adminApi";
import { useAuthStore } from "@/stores/useTerminalStore";
import css from "./cycle.module.css";

const stamp = new Intl.DateTimeFormat("zh-CN", {
  timeZone: "Asia/Shanghai",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
});
const short = (day: string) => day.slice(5).replace("-", "/");
const pct = (n: number | null) => (n == null ? "—" : n.toFixed(1) + "%");
const yuan = (n: number | null) => (n == null ? "—" : n > 0 && n < 0.0001 ? "< ¥0.0001" : "¥" + n.toFixed(4));

export function elapsed(n: number | null) {
  if (n == null || !Number.isFinite(n) || n < 0) return "—";
  if (n < 1) return "< 1 分钟";
  if (n < 60) return +n.toFixed(1) + " 分钟";
  return n < 1440 ? +(n / 60).toFixed(1) + " 小时" : +(n / 1440).toFixed(1) + " 天";
}

function Reading({ label, value, context }: { label: string; value: ReactNode; context: string }) {
  return (
    <div>
      <dt>{label}</dt>
      <dd className="font-mono-num">{value}</dd>
      <dd>{context}</dd>
    </div>
  );
}

function Trend({ weeks, current, choose }: { weeks: Week[]; current: Week; choose: (key: string) => void }) {
  const [measure, setMeasure] = useState<"completed" | "active" | "checking">("completed");
  const max = Math.max(1, ...weeks.map((w) => w[measure]));
  return (
    <section className={css.chart}>
      <div className={css.toolbar}>
        <div role="group" aria-label="趋势指标" className="flex flex-wrap gap-1">
          {(
            [
              ["completed", "完成全程"],
              ["active", "主动使用"],
              ["checking", "核验情景"],
            ] as const
          ).map(([key, label]) => (
            <button
              key={key}
              aria-pressed={key === measure}
              className="desk-button"
              onClick={() => setMeasure(key)}
            >
              {label}
            </button>
          ))}
        </div>
        <span className="text-ink2">每周人数 · 选择一周查看明细</span>
      </div>
      <div className={css.bars} role="group" aria-label="选择周次">
        {weeks
          .slice()
          .reverse()
          .map((w, i) => {
            const height = (100 * w[measure]) / max;
            return (
              <button
                key={w.monday}
                aria-pressed={w === current}
                onClick={() => choose(w.monday)}
                aria-label={w.monday + " 至 " + w.through + "，" + w[measure] + " 人"}
                className="font-mono-num"
              >
                <strong>{w[measure]}</strong>
                <span>
                  <i style={{ height: height + "%", minHeight: height > 0 ? 4 : 0 }} />
                </span>
                <time className={i % 2 === 0 && i !== weeks.length - 1 ? css.thin : ""}>
                  {i === weeks.length - 1 ? "本周" : short(w.monday)}
                </time>
              </button>
            );
          })}
      </div>
    </section>
  );
}

export function Breakdown({ w }: { w: Week }) {
  const known = w.correct + w.false_positive + w.missed + w.quiet;
  return (
    <div className={css.grid}>
      <section>
        <h2>
          <ScanSearch size={16} />
          计划与核验
        </h2>
        <dl>
          <Reading
            label="发现到首次确认"
            value={elapsed(w.median_minutes)}
            context={"中位数 · 可计时 " + w.timed_plans + " / 新计划 " + w.confirmations}
          />
          <Reading
            label="过期收盘记录"
            value={pct(w.stale_pct)}
            context={w.stale + " / 可判定 " + w.dated + " 次 · 日期不明 " + w.missing}
          />
        </dl>
        <p>
          主动发现 <b>{w.discovered}</b> 人　确认或恢复 <b>{w.planned}</b> 人　核验 <b>{w.checking}</b> 人
        </p>
        <details>
          <summary>共 {w.checks} 次核验 · 哪些未计入全程</summary>
          <p>
            结论待定 {w.unknown_outcome} 次，缺少发现依据 {w.unlinked} 次，未见后续跟踪 {w.untracked}{" "}
            次，历史记录缺少核验依据 {w.without_evidence} 次。按前述顺序，每次只归入一类。
          </p>
          <p>
            用首次确认前最早可核实的发现时间计时。收盘记录与核验时应有的最近交易日比较，日期不明单列。各阶段分别按人去重，可跨周完成。
          </p>
        </details>
      </section>
      <section>
        <h2>
          <BellRing size={16} />
          提醒表现
        </h2>
        <dl>
          <Reading
            label="误报占比"
            value={pct(w.false_pct)}
            context={w.false_positive + " / 报告收到 " + (w.correct + w.false_positive)}
          />
          <Reading
            label="漏报占比"
            value={pct(w.missed_pct)}
            context={w.missed + " / 报告到价 " + (w.correct + w.missed)}
          />
        </dl>
        <p>
          提醒记录 <b>{w.delivered}</b> 条　合并重复 <b>{w.merged}</b> 次　有用 <b>{w.useful}</b>　打扰{" "}
          <b>{w.noise}</b>
        </p>
        <details>
          <summary>成员核对 {known} 项 · 如何解释反馈</summary>
          <p>
            到价收到 {w.correct} 项，未到价也未收到 {w.quiet}{" "}
            项。仅统计主动核对的提醒，同版计划同一价位取周内最后一次明确提交，无法判断的反馈不计。样本不代表全部提醒。
          </p>
          <p>提醒记录按首次触发归周，反映合并后的条数与当前评价，和核验反馈分开计数。</p>
        </details>
      </section>
      <section>
        <h2>
          <UsersRound size={16} />
          持续使用
        </h2>
        <dl>
          <Reading
            label="上周成员留存"
            value={pct(w.retained_pct)}
            context={"本期仍使用 " + w.returning + " / 上周 " + w.previous_active}
          />
          <Reading label="主动使用人数" value={w.active} context={"其中 " + w.completed + " 人已完成全程"} />
        </dl>
        <p>按研究、计划、复盘等主动操作去重，自动采集和后台执行不计入。</p>
      </section>
      <section>
        <h2>
          <BookOpenCheck size={16} />
          研究成本
        </h2>
        <dl>
          <Reading
            label="每份平台报告估算"
            value={yuan(w.per_report)}
            context={"匹配费用 " + w.priced + " / 平台报告 " + w.platform_reports}
          />
          <Reading
            label="已匹配费用合计"
            value={yuan(w.cost)}
            context={"缺费用记录 " + (w.platform_reports - w.priced) + " 份"}
          />
        </dl>
        <p>
          个人模型 <b>{w.personal_reports}</b> 份　规则分析 <b>{w.rules_reports}</b> 份　均单独统计。
        </p>
        <details>
          <summary>费用范围</summary>
          <p>
            仅计成功生成且有对应平台用量记录的研究报告。金额为人民币估算，无法确认费用或没有样本时显示横杠。
          </p>
        </details>
      </section>
    </div>
  );
}

function CycleDetail({ data }: { data: ApiMemberCycles }) {
  const [monday, setMonday] = useState("");
  const w = data.weeks.find((row) => row.monday === monday) ?? data.weeks[0];
  if (!w) return <p>暂无可查看的周次。</p>;
  return (
    <>
      <div className={css.hero}>
        <section aria-live="polite">
          <time className="font-mono-num text-optic">
            {w.monday} — {short(w.through)}
            {w === data.weeks[0] ? " · 本周截至目前" : ""}
          </time>
          <h2>完成研究全程</h2>
          <div className={css.total}>
            <strong className="font-mono-num">{w.completed}</strong> 人
          </div>
          <p>
            完成 <b>{w.completed_plans}</b> 份计划的跟踪和核验
          </p>
        </section>
        <Trend weeks={data.weeks} current={w} choose={setMonday} />
      </div>
      <details className={css.criteria}>
        <summary>统计规则 · 已排除管理员、演示账号及 {data.test_accounts} 个测试账号</summary>
        <p>
          按北京时间周一至周日统计。同一成员从手动自选、关联笔记或研究池发现标的，确认计划后，有同版到价提醒或关联笔记跟踪记录，并核验得到明确结论，才算完成研究全程。条件不符而放弃也算，无需成交。
        </p>
        <p>按核验所在周统计，成员和计划各自去重。仅展示汇总。测试账号可在用户详情中标记，对全部周次生效。</p>
      </details>
      <Breakdown w={w} />
    </>
  );
}

export function CycleOverview() {
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const [span, setSpan] = useState(8);
  const q = useQuery({
    queryKey: ["member-cycles", owner, span],
    queryFn: () => adminApi.getCycles(span),
    enabled: !!owner,
    gcTime: 0,
    retry: false,
    staleTime: 60_000,
  });
  return (
    <div className={css.wrap}>
      <div className={css.toolbar}>
        <div className="flex flex-wrap gap-1">
          {[4, 8, 13].map((n) => (
            <button key={n} className="desk-button" aria-pressed={n === span} onClick={() => setSpan(n)}>
              近 {n} 周
            </button>
          ))}
        </div>
        <div className="flex items-center gap-3">
          {q.data && (
            <span className="font-mono-num flex items-center gap-1 text-ink2">
              <Clock3 size={13} />
              北京时间 {stamp.format(new Date(q.data.as_of))}
            </span>
          )}
          <button className="desk-button" onClick={() => void q.refetch()} disabled={q.isFetching}>
            <RefreshCw size={14} className={q.isFetching ? "animate-spin" : ""} />
            刷新
          </button>
        </div>
      </div>
      {q.isPending && <p role="status">正在汇总研究记录…</p>}
      {q.isError && (
        <p role="alert" className="text-gold">
          读取失败。{q.data ? "当前保留上次结果。" : ""}
          <button className="desk-button" onClick={() => void q.refetch()}>
            重新读取
          </button>
        </p>
      )}
      {q.data && <CycleDetail data={q.data} />}
    </div>
  );
}
