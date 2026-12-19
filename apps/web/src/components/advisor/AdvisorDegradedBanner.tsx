import { readable, type AdvisorDegradedInfo } from "./advisorTypes";

const labels: Record<string, string> = {
  trade_date: "盘面日期",
  as_of: "行情日期",
  name: "股票",
  price: "参考价",
  pct_chg: "涨跌幅",
  position_cap_pct: "总仓上限",
  single_pos_cap_pct: "单票上限",
  emotion_stage: "情绪阶段",
  vol_mult: "量比",
  ma5: "五日线",
  ma10: "十日线",
  zt_cnt: "涨停家数",
  dt_cnt: "跌停家数",
  lhb_profile: "龙虎榜席位",
  lhb_net_yi: "龙虎榜净额（亿）",
  hot_rank: "人气排名",
};
export function AdvisorDegradedBanner({
  info,
  retry,
  disabled,
}: {
  info: AdvisorDegradedInfo;
  retry: () => void;
  disabled?: boolean;
}) {
  const rows = Object.entries(info.facts_snapshot || {}).flatMap(([key, val]) => {
    if (!labels[key] || !((typeof val === "string" && val) || (typeof val === "number" && Number.isFinite(val))))
      return [];
    return [[labels[key], readable(String(val)) + (key.includes("pct") ? "%" : "")]];
  });
  return (
    <section
      role="status"
      className="my-2 rounded-md border border-gold border-l-4 bg-panel p-3 text-xs leading-5 text-ink1"
    >
      <div className="flex items-center justify-between gap-2">
        <strong className="rounded bg-gold px-1.5 text-[var(--gold-ink)]">服务降级</strong>
        {info.retryable && (
          <button
            type="button"
            disabled={disabled}
            className="rounded border border-gold px-3 py-1 font-semibold hover:bg-subtle"
            onClick={retry}
          >
            重试
          </button>
        )}
      </div>
      <p className="mt-1">{readable(info.reason_cn)}</p>
      {!!rows.length && (
        <details className="mt-1">
          <summary className="cursor-pointer">基础数据速览</summary>
          <dl>
            {rows.map(([label, value]) => (
              <div key={label} className="flex justify-between gap-1">
                <dt>{label}</dt>
                <dd className="font-mono-num">{value}</dd>
              </div>
            ))}
          </dl>
        </details>
      )}
    </section>
  );
}
