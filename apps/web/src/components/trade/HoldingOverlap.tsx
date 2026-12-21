"use client";

import { EmptyState } from "@/components/shared/EmptyState";
import { InfoTip } from "@/components/shared/InfoTip";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { afterJournalCheck } from "@/components/alerts/checkJournal";
import { useDisciplinePreview } from "./useDisciplinePreview";
import { localTime } from "@/components/alerts/memberAlerts";
import { request } from "@/lib/httpClient";
import type { Journal, DisciplineCheck, Stock } from "./journal";
import css from "./TradeDesk.module.css";

type Group = { symbols: string[]; cost_pct: number | null };
type Overlap = {
  as_of: string | null;
  coverage: number | null;
  through: string;
  unmatched: string[];
  overlaps: (Group & { name: string })[];
  events: (Group & { title: string; source: string; url?: string | null; at: string; seen: string })[];
};

function Limits({ journal }: { journal: Journal }) {
  const member = useAuthStore((s) => s.authUser?.user_id);
  const token = useAuthStore((s) => s.accessToken);
  const inbox = useTerminalStore((s) => s.openNotificationDrawer);
  const cache = useQueryClient();
  const { error, settings, refresh, notices, loading, configured } = useDisciplinePreview(journal.revision);
  const verify = useMutation({
    mutationFn: () =>
      request<DisciplineCheck>("/monitor/discipline", {
        method: "POST",
        token,
        body: JSON.stringify({ revision: journal.revision }),
      }),
    retry: false,
    onSuccess: (data) => {
      if (member) afterJournalCheck(cache, member, data);
    },
  });

  return (
    <section className="space-y-2 rounded-subtle bg-subtle p-3">
      <header className="flex flex-wrap items-center gap-1">
        <b className="mr-auto">个人纪律 · 全部真实组合</b>
        <button className="desk-button !text-optic" onClick={() => inbox("alerts")}>
          提醒偏好
        </button>
        {!!configured && (
          <button disabled={verify.isPending} className={css.secondary} onClick={() => verify.mutate()}>
            现在核验
          </button>
        )}
      </header>
      {error ? (
        <button className="text-optic" onClick={() => void refresh()}>
          暂不能核对全部组合，刷新账本或重试
        </button>
      ) : (
        settings && (
          <p className="flex flex-wrap gap-2 text-ink2">
            {settings.single_limit && (
              <span className="font-mono-num">单股成本 ≤ {settings.single_limit}%</span>
            )}
            {settings.industry_limit && (
              <span className="font-mono-num">行业成本 ≤ {settings.industry_limit}%</span>
            )}
            {settings.check_thesis && <span>原判断失效提醒</span>}
            {settings.check_unplanned && <span>标记计划外时提醒</span>}
            {!configured && !settings.check_unplanned && <span>可在提醒偏好中选择需要核验的纪律。</span>}
          </p>
        )
      )}
      {verify.isError && <p className="text-gold">未能核验，请刷新账本重试。</p>}
      {loading && <p role="status">核对持仓与个人上限…</p>}
      {notices.map((finding, i) => (
        <p className="text-gold" key={i}>
          {finding.message}
        </p>
      ))}
      {configured && !error && !loading && !notices.length && (
        <p className="text-ink2">已核验的条件未发现超限。缺少行业或自评时无法判断对应条件。</p>
      )}
    </section>
  );
}

export function HoldingOverlap({ journal, watch }: { journal: Journal; watch: (s: Stock) => void }) {
  const { account, revision } = journal;
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const token = useAuthStore((s) => s.accessToken);
  const query = useQuery({
    queryKey: ["holding-risk", owner, account, revision, journal.book_id, journal.as_of],
    queryFn: ({ signal }) =>
      request<Overlap>(
        "/user/trades/overlap?account=" +
          account +
          "&revision=" +
          revision +
          "&book_id=" +
          (journal.book_id ?? "main"),
        { token, signal }
      ),
    enabled: !!owner && !!token,
    staleTime: 60_000,
    retry: false,
  });
  const data = query.data;
  const positions = new Map(journal.positions.map((p) => [p.symbol, p]));
  const stocks = (symbols: string[]) => (
    <div className="flex flex-wrap gap-x-3">
      {symbols.map((symbol) => {
        const p = positions.get(symbol);
        return (
          p && (
            <button key={symbol} className="text-optic" onClick={() => watch(p)}>
              {p.name} ↗
            </button>
          )
        );
      })}
    </div>
  );
  return (
    <>
      {account === "actual" && <Limits key={revision} journal={journal} />}
      {query.isError ? (
        <button className="desk-button" onClick={() => void query.refetch()}>
          未能核对关联资料，刷新重试
        </button>
      ) : !data ? (
        <p>正在核对共同题材…</p>
      ) : (
        <>
          <section className="space-y-2 leading-5">
            <div className="flex flex-wrap justify-between gap-2">
              <h3 className="flex items-center gap-1 font-semibold">
                共同题材
                <InfoTip
                  label="共同题材成本占比"
                  content="按各题材所涉股票的成本合计，占全部持仓成本的比例。同一股票可涉及多个题材，各项不能相加。"
                />
              </h3>
              <span className="font-mono-num text-ink2">
                {data.as_of ?? "日期待核"}　成本覆盖 {data.coverage == null ? "—" : data.coverage + "%"}
              </span>
            </div>
            {data.overlaps.map((item) => (
              <div key={item.name} className="rounded-subtle bg-subtle p-3">
                <div className="flex items-center justify-between">
                  <b>{item.name}</b>
                  <span className="font-mono-num">{item.cost_pct == null ? "—" : item.cost_pct + "%"}</span>
                </div>
                {stocks(item.symbols)}
              </div>
            ))}
            {!data.overlaps.length && (
              <p className="text-ink2">
                {data.as_of ? "已覆盖部分未发现两只以上共同题材。" : "缺少对应日期的题材成分。"}
              </p>
            )}
            {!!data.unmatched.length && (
              <div className="flex flex-wrap gap-x-2 text-ink2">未覆盖　{stocks(data.unmatched)}</div>
            )}
          </section>
          <section className="space-y-2 leading-5">
            <div className="flex flex-wrap items-center justify-between">
              <h3 className="flex items-center gap-1 font-semibold">
                相关公开信息 · 近七天
                <InfoTip
                  label="公开信息核对说明"
                  content="仅列有发布及收录时间的公开信息，最多展示二十条。请结合原文核对关联，并留意未收录的持仓事件。"
                />
              </h3>
              <time className="font-mono-num text-ink2">{localTime(data.through)}</time>
            </div>
            {data.events.map((e, i) => (
              <article key={i} className="space-y-1 rounded-subtle bg-subtle p-3">
                <p className="break-words">
                  {e.url ? (
                    <a target="_blank" rel="noreferrer" className="hover:text-optic" href={e.url}>
                      {e.title} ↗
                    </a>
                  ) : (
                    e.title
                  )}
                </p>
                <p className="text-ink2">
                  {e.source} · 发布 <time className="font-mono-num">{localTime(e.at)}</time>
                  {"　"}收录 <time className="font-mono-num">{localTime(e.seen)}</time>
                  {"　"}关联成本占比{" "}
                  <b className="font-mono-num">{e.cost_pct == null ? "—" : e.cost_pct + "%"}</b>
                </p>
                {stocks(e.symbols)}
              </article>
            ))}
            {!data.events.length && <EmptyState title="暂无可核实的匹配记录" />}
          </section>
        </>
      )}
    </>
  );
}
