"use client";

import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { ApiRuleRetention, ApiRunningRule } from "@pgc-ai/api-contract";
import { ArrowDown, ArrowUp, ChevronsUp, RefreshCw } from "lucide-react";
import { request } from "@/lib/httpClient";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { fmtDateStr } from "./membershipTime";
import { condition, moveRule, rulePreview } from "./ruleForecast";

type Market = ApiRuleRetention["market"];
const path = "/monitor/retention";
const button =
  "grid size-8 shrink-0 place-items-center rounded-lg text-ink2 hover:bg-optic/15 hover:text-optic disabled:opacity-25";
const labels: Record<Market, string> = { CN_A: "A 股", US: "美股" };

function Controls({ owner, token }: { owner: string; token: string }) {
  const cache = useQueryClient();
  const [market, setMarket] = useState<Market>("CN_A");
  const [period, setPeriod] = useState(0);
  const [draft, setDraft] = useState<{ version: string; rows: ApiRunningRule[] }>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const key = ["rule-retention", owner, market];
  const query = useQuery({
    queryKey: key,
    queryFn: ({ signal }) => request<ApiRuleRetention>(path + "?market=" + market, { token, signal }),
    staleTime: 0,
    refetchOnWindowFocus: true,
  });
  const data = query.data;
  const active = data?.rules.filter((row) => !row.inactive) ?? [];
  const inactive = data?.rules.filter((row) => row.inactive) ?? [];
  const rows = draft?.rows ?? active;
  const current = data?.timeline[period] ?? data?.timeline[0];
  const preview = current ? rulePreview(rows, current) : null;
  const stale = !!draft && draft.version !== data?.version;
  const changed = !!draft && draft.rows.some((r, i) => r.rule_id !== active[i]?.rule_id);
  const previous = data?.timeline[0] ? rulePreview(active, data.timeline[0]) : null;

  function move(index: number, to: number) {
    if (!data || stale || busy) return;
    setDraft({ version: data.version, rows: moveRule(rows, index, to) });
    setNotice("");
  }

  async function save() {
    if (!data || !changed || !draft || stale || busy) return;
    setBusy(true);
    try {
      const result = await request<ApiRuleRetention>(path, {
        token,
        method: "PUT",
        body: JSON.stringify({ market, version: draft.version, order: rows.map((r) => r.rule_id) }),
      });
      if (useAuthStore.getState().authUser?.user_id !== owner) return;
      cache.setQueryData(key, result);
      setDraft(undefined);
      setNotice("已保存，当前和后续名额均按此顺序安排。");
      for (const family of ["member-inbox", "us-rules", "us-night"])
        void cache.invalidateQueries({ queryKey: [family, owner] });
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "保存失败，请刷新后重试");
      void query.refetch();
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-label="盯盘顺序" className="panel-card space-y-3 p-4 text-xs text-ink2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-bold text-ink1">盯盘顺序</h3>
        <div className="flex items-center gap-1">
          {(["CN_A", "US"] as const).map((m) => (
            <button
              key={m}
              type="button"
              aria-pressed={m === market}
              className="h-8 rounded-lg px-3 aria-pressed:bg-optic/15 aria-pressed:text-optic disabled:opacity-50"
              disabled={changed || busy}
              onClick={() => {
                setMarket(m);
                setDraft(undefined);
                setPeriod(0);
                setNotice("");
              }}
            >
              {labels[m]}
            </button>
          ))}
          <button
            aria-label="刷新盯盘顺序"
            type="button"
            className={button}
            disabled={busy || changed}
            onClick={() => {
              setDraft(undefined);
              setNotice("");
              void query.refetch();
            }}
          >
            <RefreshCw size={14} />
          </button>
        </div>
      </div>
      {query.isError ? (
        <p role="alert">加载失败，请刷新。</p>
      ) : !data || !current || !preview ? (
        <p>正在核对监控名额…</p>
      ) : (
        <>
          <div className="flex flex-wrap items-center justify-between gap-2">
            {data.timeline.length > 1 ? (
              <select
                aria-label="名额生效时间"
                value={period}
                onChange={(e) => setPeriod(+e.target.value)}
                className="font-mono-num h-9 max-w-full rounded-lg bg-subtle px-2 text-ink1"
              >
                {data.timeline.map((t, i) => (
                  <option value={i} key={i}>
                    {t.at ? fmtDateStr(t.at) + " 起" : "现在"} · {t.plan} · {t.cap ?? "不限"} 条
                  </option>
                ))}
              </select>
            ) : (
              <span>
                {current.plan} · {current.cap === null ? "不限名额" : "最多运行 " + current.cap + " 条"}
              </span>
            )}
            <span role="status">
              {(current.at || changed) && "预计 "}
              <b className="font-mono-num text-optic">{preview.live}</b> 条运行
              {!!preview.paused && (
                <>
                  {" "}
                  · <b className="font-mono-num text-gold">{preview.paused}</b> 条超额暂停
                </>
              )}
            </span>
          </div>
          {!!rows.length ? (
            <>
              <p className="leading-5">
                按列表从上到下运行，超出名额的规则会暂停，名额恢复后自动接续。两个市场分别排序。
              </p>
              <ol className="max-h-[23rem] space-y-1 overflow-auto overscroll-contain">
                {rows.map((row, i) => {
                  const state = preview.states.get(row.rule_id);
                  const prev = previous?.states.get(row.rule_id);
                  return (
                    <li
                      key={row.rule_id}
                      className="flex flex-wrap items-center gap-2 rounded-lg bg-subtle px-2 py-1.5"
                    >
                      <span className="font-mono-num">{i + 1}</span>
                      <div className="min-w-24 flex-1">
                        <b className="break-all text-ink1">{row.name}</b>
                        {row.name !== row.symbol && (
                          <span className="font-mono-num ml-1 break-all text-[11px]">{row.symbol}</span>
                        )}
                        <p className="font-mono-num mt-1 text-[11px]">{condition(row)}</p>
                      </div>
                      <span className="flex flex-wrap items-center gap-1">
                        {prev && prev !== state && <span className="hidden sm:inline">{prev} →</span>}
                        <span className={state === "运行" ? "text-optic" : "text-gold"}>{state}</span>
                      </span>
                      <span className="ml-auto flex items-center">
                        {(
                          [
                            [ChevronsUp, "置顶", 0],
                            [ArrowUp, "上移", i - 1],
                            [ArrowDown, "下移", i + 1],
                          ] as const
                        ).map(([Glyph, title, to]) => {
                          return (
                            <button
                              type="button"
                              key={String(title)}
                              aria-label={String(title) + " " + row.symbol}
                              title={String(title)}
                              disabled={busy || stale || to < 0 || to >= rows.length || to === i}
                              className={button}
                              onClick={() => move(i, to)}
                            >
                              <Glyph size={15} />
                            </button>
                          );
                        })}
                      </span>
                    </li>
                  );
                })}
              </ol>
            </>
          ) : (
            <p>当前没有可运行的{labels[market]}规则。可从看盘页添加价格提醒。</p>
          )}
          {!!inactive.length && (
            <details>
              <summary className="cursor-pointer py-1">未占名额 · {inactive.length} 条</summary>
              {inactive.map((r) => (
                <p key={r.rule_id} className="mt-1 break-all">
                  {r.name} · {condition(r)} · {r.inactive}
                </p>
              ))}
            </details>
          )}
        </>
      )}
      {(changed || stale) && (
        <div className="flex flex-wrap items-center justify-end gap-2">
          <span className="mr-auto text-gold">
            {stale ? "规则或名额有变化，请重新核对。" : "保存后立即调整当前顺序"}
          </span>
          <button
            type="button"
            className="desk-button"
            disabled={busy}
            onClick={() => {
              setDraft(undefined);
              setNotice("");
            }}
          >
            放弃调整
          </button>
          <button
            type="button"
            className="h-9 rounded-[5px] bg-optic px-3 font-semibold text-[var(--control-ink)] disabled:opacity-50"
            disabled={busy || stale || query.isError}
            onClick={save}
          >
            保存顺序
          </button>
        </div>
      )}
      {notice && (
        <p role="status" className="text-ink1">
          {notice}
        </p>
      )}
    </section>
  );
}

export function RuleRetention() {
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const token = useAuthStore((s) => s.accessToken);
  const hidden = useTerminalStore((s) => s.hideSymbols || s.hideResearch || s.privacyMode);
  if (hidden) return <p className="panel-card p-4 text-xs text-ink2">隐私遮挡已开启，暂时收起盯盘规则。</p>;
  if (!owner || !token) return null;
  return <Controls key={owner} owner={owner} token={token} />;
}
