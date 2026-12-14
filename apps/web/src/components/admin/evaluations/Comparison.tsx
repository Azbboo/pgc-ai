import type { ApiAssessmentReport } from "@pgc-ai/api-contract";
import { active, describe, lines, stamp, states } from "./model";
import css from "./style.module.css";

const labels = [
  "事实正确率",
  "引证可追溯率",
  "反证覆盖",
  "时点判断",
  "识别缺口",
  "漏答数",
  "无依据引证",
  "失败案例",
  "耗时中位数",
  "费用估算合计",
];

export function Comparison({ r }: { r: ApiAssessmentReport }) {
  const scores = r.scores.map((s, i) => lines(s, r.methods[i].mode === "platform"));
  return (
    <section className={css.summary}>
      <div className={css.row}>
        <b>
          {states[r.state]} · {r.processed} / {r.total} 例次
        </b>
        <span className="font-mono-num text-ink2">{stamp(r.submitted_at)} 提交</span>
      </div>
      {active(r) && (
        <p role="status">结果按已返回的案例更新。北京时间 {stamp(r.expires_at)} 前未启动的评测会自动截止。</p>
      )}
      <div className={css.legend}>
        {r.methods.map((m, i) => (
          <div key={m.key}>
            <strong>{i === 0 ? "甲" : "乙"}</strong>
            <div>
              <b>{describe(m)}</b>
              <small className="font-mono-num">版本 {m.version.slice(0, 10)}</small>
            </div>
          </div>
        ))}
      </div>
      <div className={css.scores} role="table" aria-label="评测结果对照">
        <div role="row">
          <b role="columnheader">核对项目</b>
          <b role="columnheader">甲</b>
          <b role="columnheader">乙</b>
        </div>
        {labels.map((label, j) => (
          <div key={label} role="row">
            <span role="rowheader">{label}</span>
            {scores.map((s, i) => (
              <div key={i} className="font-mono-num" role="cell">
                <b>{s[j][0]}</b>
                <small>{s[j][1]}</small>
              </div>
            ))}
          </div>
        ))}
      </div>
      <details>
        <summary>统计口径与版本</summary>
        <p>
          题库 {r.version.slice(0, 10)}
          。每例含两道事实题和反证、时点、资料缺口各一题。事实按判断计分，引用要求完整匹配应引的原件，其余三项须判断和引用同时正确。
        </p>
        <p>
          没有回答计为漏答。出错、取消和超时的案例都进入分母。模型费用按平台计价估算，缺费用时不按零元合计。仅反映这组题的表现。
        </p>
        {r.methods.map((m, i) => (
          <p key={i}>
            {i === 0 ? "甲" : "乙"} · {m.instruction}
          </p>
        ))}
      </details>
    </section>
  );
}
