"use client";

import Link from "next/link";
import { useSearchParams, useRouter } from "next/navigation";
import { ArrowLeft, ChevronDown, Plus, RefreshCw } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import { useInfiniteQuery, useQueryClient } from "@tanstack/react-query";
import { create } from "zustand";
import { useGuestAuthGate } from "@/hooks/useAuthRedirect";
import { useResearchPreferences } from "@/hooks/useResearchPreferences";
import { publishMemberChange } from "@/hooks/useMemberChanges";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { prepareWatchReturn } from "@/stores/studyViewport";
import { useSheetField } from "@/hooks/useSheetField";
import { useResearchBridge } from "@/stores/researchBridge";
import { checkTime } from "../notebookModel";
import { exact } from "../library/client";
import { Composer, draft, type Draft, type Origin } from "./Composer";
import { Tracking, tracking } from "./Tracking";
import { jobs, seed, status, type Job, type Proposal, type Report } from "./model";
import s from "../library/Library.module.css";
import t from "./Tasks.module.css";

const route = "/agent?mode=study";
const useDrafts = create<{ list: Draft[]; origins: Record<string, Origin> }>(() => ({
  list: [],
  origins: {},
}));
useAuthStore.subscribe((next, prev) => {
  if (next.authUser?.user_id !== prev.authUser?.user_id) useDrafts.setState({ list: [], origins: {} });
});

export function TaskDesk() {
  const user = useAuthStore((s) => s.authUser?.user_id);
  const hide = useTerminalStore((s) => s.hideResearch || s.hideSymbols);
  const gate = useGuestAuthGate();
  if (hide) return null;
  if (!user)
    return (
      <div className="grid min-h-72 place-items-center rounded-xl bg-panel text-xs">
        <button className="desk-button !text-optic" onClick={() => gate("登录后创建研究任务")}>
          登录后创建研究任务
        </button>
      </div>
    );
  return <Board key={user} owner={user} />;
}

function Board({ owner }: { owner: string }) {
  const params = useSearchParams();
  const key = params.get("job");
  const valid = key && /^[a-f0-9]{32}$/.test(key) ? key : null;
  const version = params.get("version");
  const broken = (params.has("job") || version !== null) && !valid;
  const router = useRouter();
  const { prefs, loading } = useResearchPreferences();
  const scope = useResearchBridge((s) => s.scope);
  const active = useTerminalStore((s) => s.activeSymbol);
  const drafts = useDrafts((s) => s.list);
  const title = useRef<HTMLDivElement>(null);
  const seeded = useRef(false);
  const [chosen, pick] = useSheetField<string | undefined>("research/working", undefined);
  const listId = useId();
  const [expanded, setExpanded] = useState(false);
  const cache = useQueryClient();
  const list = useInfiniteQuery({
    queryKey: ["user", owner, "jobs", "list"],
    initialPageParam: 0,
    queryFn: ({ signal, pageParam }) => jobs.list(pageParam, signal),
    getNextPageParam: (page, _, offset) => (page.length === 40 ? offset + 40 : undefined),
    refetchInterval: (query) => (query.state.data?.pages.some((g) => g.some(tracking)) ? 10_000 : 60_000),
    staleTime: 0,
    retry: 1,
    gcTime: 0,
    refetchOnWindowFocus: true,
  });
  const records = Array.from(new Map(list.data?.pages.flat().map((row) => [row.key, row])).values());
  const selected = valid || broken ? undefined : (drafts.find((d) => d.id === chosen) ?? drafts[0]);
  const current = selected || broken ? null : (valid ?? records[0]?.key);
  const priorOrigin = useDrafts((s) => (current ? s.origins[current] : undefined));
  const back = selected?.origin ?? priorOrigin;
  const edit = (value: Draft) => {
    setExpanded(false);
    const list = useDrafts.getState().list;
    useDrafts.setState({ list: [value, ...list.filter((r) => r.id !== value.id)] });
    pick(value.id);
    if (valid || broken) router.push(route);
  };
  const view = (id: string, v?: number) => {
    setExpanded(false);
    pick(undefined);
    const dest = route + "&job=" + id + (v ? "&version=" + v : "");
    if (id === valid) router.replace(dest, { scroll: false });
    else router.push(dest, { scroll: false });
  };
  const remove = () => {
    if (!selected) return;
    useDrafts.setState(({ list }) => ({ list: list.filter((d) => d.id !== selected.id) }));
    pick(undefined);
  };
  function done(r: Job) {
    if (back)
      useDrafts.setState(({ origins }) => {
        const next = { ...origins, [r.key]: back };
        return { origins: Object.fromEntries(Object.entries(next).slice(-50)) };
      });
    remove();
    void cache.invalidateQueries({ queryKey: ["user", owner, "jobs"] });
    void cache.invalidateQueries({ queryKey: ["member-inbox", owner] });
    publishMemberChange(owner, "research");
    view(r.key);
    useTerminalStore.getState().pushToast({ tone: "success", title: "研究任务 · " + status[r.status] });
  }
  useEffect(() => {
    if (valid || broken || loading || useAuthStore.getState().authUser?.user_id !== owner) return;
    const state = useResearchBridge.getState();
    if (!state.scope || state.scope !== scope) return;
    const p = seed(scope, active, prefs);
    p.scope.materials = state.sources.map(exact);
    p.scope.method = state.method ? exact(state.method) : null;
    const next = {
      ...draft(p),
      locked: !!scope.locked,
      clipped: scope.clipped,
      origin: scope.returnTo ? { href: scope.returnTo, watch: scope.watch } : undefined,
    };
    seeded.current = true;
    useDrafts.setState(({ list }) => ({ list: [next, ...list] }));
    pick(next.id);
    state.clear();
  }, [scope, active, prefs, loading, valid, broken, owner, pick]);
  useEffect(() => {
    if (
      !seeded.current &&
      !loading &&
      !scope &&
      list.isSuccess &&
      !records.length &&
      !valid &&
      !broken &&
      !useDrafts.getState().list.length &&
      !useResearchBridge.getState().scope &&
      useAuthStore.getState().authUser?.user_id === owner
    ) {
      seeded.current = true;
      useDrafts.setState({ list: [draft(seed(null, active, prefs))] });
    }
  }, [list.isSuccess, records.length, active, prefs, scope, valid, broken, loading, owner]);
  useEffect(() => {
    if (!title.current) return;
    title.current.scrollTop = 0;
    if (window.innerWidth < 1024 && (valid || selected?.p.scope.source))
      title.current.scrollIntoView({ block: "start" });
  }, [current, selected?.id, selected?.p.scope.source, valid]);
  function fromProposal(p: Proposal, prior?: Job) {
    if (!prior) {
      const newEnd = new Date(Date.now() + 86400_000 * (p.frequency === "once" ? 1 : 30)).toISOString();
      p = {
        ...p,
        starts: null,
        expires: newEnd,
        budget: 0,
        scope: { ...p.scope, provider: "rules", materials: [], memories: [], method: null },
      };
    }
    edit({ ...draft(p, prior), origin: back });
  }
  function follow(r: Report, frozen: boolean) {
    const p = seed(null, "", prefs);
    const excerpt = [r.scope.question, r.model?.conclusion || r.analysis.summary].join("\n").slice(0, 2000);
    edit({
      origin: { href: route + "&job=" + r.key + "&version=" + r.revision },
      ...draft({
        ...p,
        scope: {
          ...p.scope,
          symbols: r.scope.symbols,
          follow: exact(r),
          basis: frozen ? "frozen" : "current",
          source: "追问第 " + r.revision + " 版 · " + (frozen ? "沿用证据" : "按最新资料"),
          excerpt,
          question: frozen ? "当时有哪些条件不支持原判断？" : "更新证据后，原判断发生了哪些变化？",
        },
      }),
    });
  }
  return (
    <div className={s.space + " " + t.desk}>
      <aside className={s.index + " " + t.rail} data-open={expanded}>
        <div className={s.head}>
          <button
            className={s.primary}
            disabled={loading}
            onClick={() => edit(draft(seed(null, active, prefs)))}
          >
            <Plus size={14} />
            新建研究
          </button>
          <button
            type="button"
            className={"desk-button " + t.compact}
            aria-expanded={expanded}
            aria-controls={listId}
            onClick={() => setExpanded(!expanded)}
          >
            任务列表
            <ChevronDown size={14} className={expanded ? "rotate-180" : ""} />
          </button>
          <button
            className={"desk-button " + t.refresh}
            disabled={list.isFetching}
            onClick={() => void list.refetch()}
            aria-label="刷新列表"
          >
            <RefreshCw size={14} />
          </button>
          {back && (
            <Link
              prefetch={false}
              href={back.href}
              onNavigate={() => prepareWatchReturn(back.watch)}
              className="desk-button ml-auto"
            >
              <ArrowLeft size={14} />
              返回原处
            </Link>
          )}
        </div>
        <div className={s.scroll + " " + t.list} id={listId}>
          {!!drafts.length && <p className="px-2 py-1 text-ink2">草案 · 仅本窗口暂存</p>}
          {drafts.map((d) => (
            <button
              key={d.id}
              className={s.line}
              aria-pressed={selected?.id === d.id}
              onClick={() => edit(d)}
            >
              <b className="line-clamp-2">{d.p.scope.question || "待补充研究问题"}</b>
              <span>
                {d.previous ? "调整任务" : d.p.scope.source || "未提交"}　
                {d.p.scope.symbols.map((c) => c.slice(0, 6)).join("、")}
              </span>
            </button>
          ))}
          <p className="px-2 pb-1 pt-3 text-ink2">
            {records.length
              ? "按最近更新排列"
              : list.isPending
                ? "正在读取任务…"
                : list.isError
                  ? ""
                  : "暂无已提交任务"}
          </p>
          {records.map((row) => (
            <button
              key={row.key}
              className={s.line}
              aria-pressed={current === row.key}
              onClick={() => view(row.key)}
            >
              <span className={s.head}>
                <span className={t.dot + (tracking(row) ? " text-optic" : "")} />
                {status[row.status]}
                <time className="font-mono-num ml-auto">{checkTime(row.updated_at).slice(5)}</time>
              </span>
              <b className="line-clamp-2">{row.proposal.scope.question}</b>
              <span>
                {row.proposal.scope.symbols
                  .slice(0, 2)
                  .map((c) => c.slice(0, 6))
                  .join("、")}
                {row.proposal.scope.symbols.length > 2 && " 等 " + row.proposal.scope.symbols.length + " 只"}{" "}
                · {row.finished} 份报告
              </span>
            </button>
          ))}
          {list.isError && (
            <button className="desk-button" onClick={() => void list.refetch()}>
              列表未更新，重试
            </button>
          )}
          {list.hasNextPage && (
            <button
              className="desk-button"
              onClick={() => void list.fetchNextPage()}
              disabled={list.isFetching}
            >
              更早的研究
            </button>
          )}
        </div>
      </aside>
      <div className={t.column} ref={title}>
        {broken ? (
          <div className={s.page}>
            <p className="mb-3" role="status">
              未能识别任务链接，请从任务列表选择需要查看的报告。
            </p>
            <Link href={route} className="desk-button !text-optic">
              返回研究任务
            </Link>
          </div>
        ) : selected ? (
          <Composer
            owner={owner}
            key={selected.id}
            value={selected}
            cancel={remove}
            update={(next) => {
              useDrafts.setState(({ list }) => ({ list: list.map((d) => (d.id === next.id ? next : d)) }));
            }}
            open={(ref) => view(ref.key, ref.revision)}
            done={done}
          />
        ) : current ? (
          <div className={s.page} key={current}>
            <Tracking
              owner={owner}
              jobId={current}
              version={version === null ? undefined : /^[1-9]\d{0,8}$/.test(version) ? Number(version) : 0}
              edit={fromProposal}
              pick={(ref) => view(ref.key, ref.revision)}
              follow={follow}
              done={done}
            />
          </div>
        ) : (
          <div className={s.page}>
            <button className="desk-button" onClick={() => edit(draft(seed(null, active, prefs)))}>
              <Plus size={14} />
              从当前股票开始研究
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
