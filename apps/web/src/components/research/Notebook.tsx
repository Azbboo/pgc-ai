"use client";

import { ResearchForm, researchPrimary } from "./ResearchForm";

import { useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { stockFromLink } from "@/lib/decisionSource";
import { PlanButton } from "@/components/trade/PlanDialog";
import { replayHref } from "@/components/replay/model";
import { bookmark } from "@/components/replay/journal/journal";
import { shanghaiDay, useResearchDrafts } from "@/stores/researchDrafts";
import { CircleFeed } from "./CircleFeed";
import { MyShares, ShareEditor } from "./Sharing";
import { CheckHistory } from "./CheckHistory";
import { challengeBackground, draftKey, filterNotes, followUp, horizons, periods, type Filter } from "./notebookModel";
import { publishMemberChange } from "@/hooks/useMemberChanges";
import { labels, ThesisVersions } from "./ThesisVersions";
import { useStudy } from "@/hooks/useStudy";
import { setFilters } from "@/components/theme/discoveryRoute";
import { ArchiveText, findNotes, FindArchive, noFilter } from "./ArchiveText";
import { useSheetField } from "@/hooks/useSheetField";
import { useNotebook } from "@/hooks/useNotebook";
import { useQueryClient } from "@tanstack/react-query";
import { Archive, ArrowRight, BellRing, Clock3, LockKeyhole, RefreshCw, Share2 } from "lucide-react";
import { useGuestAuthGate } from "@/hooks/useAuthRedirect";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import {
  type ResearchHorizon,
  type ResearchNote,
  type ResearchNotebook,
  type ShareDraft,
  type ShareScope,
  researchNotesApi,
} from "@/lib/researchNotesApi";
import { ApiError } from "@/lib/httpClient";

type View = "compose" | "mine" | "tasks" | "circle";

function ReturnToReplay({ note }: { note: ResearchNote }) {
  const point = bookmark(note);
  return (
    point && (
      <Link
        className="desk-button !text-optic"
        prefetch={false}
        href={replayHref(point.symbols, point.day, point.selected, point.period)}
      >
        回到当日轨迹
        <ArrowRight size={14} />
      </Link>
    )
  );
}

export function Notebook({
  symbol,
  evidence,
  sourceEvidence,
  view,
  onView,
  period,
  choosePeriod,
  common,
  makeCommon,
}: {
  period: ResearchHorizon;
  choosePeriod: (p: ResearchHorizon) => void;
  common?: ResearchHorizon;
  makeCommon?: () => void;
  sourceEvidence?: string;
  symbol: string;
  evidence: string;
  view: View;
  onView: (view: View) => void;
}) {
  const token = useAuthStore((s) => s.accessToken);
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const push = useTerminalStore((s) => s.pushToast);
  const gate = useGuestAuthGate();
  const study = useStudy();
  const client = useQueryClient();
  const book = useNotebook();
  const router = useRouter();
  const params = useSearchParams();
  const filter: Filter = horizons.find((h) => params.get("bookPeriod") === h) ?? "all";
  const setFilter = (h: Filter) => setFilters({ bookPeriod: h === "all" ? null : h });
  const currentOnly =
    params.get("bookScope") === "this" ||
    (params.get("bookScope") !== "all" && (view === "tasks" || view === "mine") && stockFromLink(params) === symbol);
  const setCurrentOnly = (only: boolean) => setFilters({ bookScope: only ? "this" : "all" });
  const [saving, setSaving] = useState(false);
  const [mine, setMine] = useState(false);
  const hiddenIdentity = useTerminalStore((s) => s.privacyMode || s.hideIdentity);
  const [sharing, setSharing] = useState<string | null>(null);
  const [error, setError] = useState("");
  const act = async (run: (auth: string) => Promise<ResearchNotebook>, message: string, after?: () => void) => {
    if (!token || !owner) {
      gate("登录后可以保存个人研究档案");
      return;
    }
    if (saving) return;
    setSaving(true);
    setError("");
    try {
      const key = ["user", owner, "notebook"];
      await client.cancelQueries({ queryKey: key });
      const result = await run(token);
      if (owner !== useAuthStore.getState().authUser?.user_id) return;
      client.setQueryData(key, result);
      void client.invalidateQueries({ queryKey: ["research-events", owner] });
      void client.invalidateQueries({ queryKey: ["user", owner, "tracking-updates"] });
      publishMemberChange(owner, "research");
      after?.();
      push({ title: message, tone: "success" });
    } catch (err) {
      setError(
        err instanceof ApiError && err.status === 409
          ? "来源或分享已变化，请重新核对后重试。"
          : err instanceof ApiError && err.status === 400
            ? "无法分享，请核对成员用户名，勿填本人。"
            : err instanceof ApiError && err.status === 422
              ? "请检查必填内容、日期及长度。分享内容中请移除联系方式、账户和交易金额。"
              : "暂时未能保存，输入内容已保留。请稍后重试。"
      );
    } finally {
      setSaving(false);
    }
  };
  const own = book.data?.notes ?? [];
  const target = params.get("note");
  const focus =
    (view === "tasks" || view === "mine") &&
    params.get("tab") === view &&
    stockFromLink(params) === symbol &&
    target &&
    /^[\da-f-]{36}$/i.test(target)
      ? target
      : undefined;
  const section = ["archive", owner, symbol].join("/");
  const [criteria, change] = useSheetField(section + "/search", noFilter);
  const [count, limit] = useSheetField(section + "/count", 20);
  const reset = () => {
    change(noFilter);
    limit(20);
  };
  const visible = filterNotes(own, view === "tasks", focus ? "all" : filter, currentOnly || focus ? symbol : null, focus);
  const notes = focus ? visible : findNotes(visible, criteria);
  const searched = !!criteria.term || criteria.state !== "all";
  const filtered = filter !== "all" || currentOnly || searched;
  const openStock = (code: string, horizon: ResearchHorizon = period) => {
    if (code === symbol) {
      choosePeriod(horizon);
      onView("compose");
      return;
    }
    router.push("/research?" + new URLSearchParams({ symbol: code, cycle: horizon }));
  };
  const follow = (note: ResearchNote) => {
    const active = !note.tracking?.active;
    void act(
      (t) => researchNotesApi.track(t, note.id, active),
      active ? "已开始跟踪，等待收盘数据" : "已停止跟踪",
      () => {
        reset();
        onView("tasks");
      }
    );
  };
  const share = (id: string, draft: ShareDraft | null, target?: ShareScope, expected?: string | null) => {
    void act(
      (t) => researchNotesApi.share(t, id, draft, target, expected),
      draft ? "已分享摘要" : "已撤回摘要",
      () => {
        setSharing(null);
        void client.invalidateQueries({ queryKey: ["user", owner, "my-shares"] });
        void client.invalidateQueries({ queryKey: ["user", owner, "summary-feed"] });
      }
    );
  };

  return (
    <div className="text-xs">
      {error && (
        <p role="alert" className="mb-3 rounded-lg bg-gold/10 p-3 leading-5 text-gold">
          {error}
        </p>
      )}
      <div hidden={view !== "compose"}>
        <div className="mb-4 flex flex-wrap items-center gap-2">
          <span className="mr-auto font-medium">研究周期</span>
          {common && common === period ? (
            <span className="text-ink2">常用</span>
          ) : makeCommon ? (
            <button className="text-optic" type="button" onClick={makeCommon}>
              设为常用
            </button>
          ) : null}
          <div role="group" aria-label="研究周期" className="inline-flex rounded-lg bg-app p-1">
            {horizons.map((h) => (
              <button
                type="button"
                className="desk-button"
                key={h}
                disabled={saving}
                aria-pressed={h === period}
                onClick={() => choosePeriod(h)}
              >
                {periods[h]}
              </button>
            ))}
          </div>
        </div>
        <ResearchForm
          key={draftKey(symbol, period)}
          symbol={symbol}
          horizon={period}
          keepPeriod={() => choosePeriod(period)}
          sourceEvidence={sourceEvidence}
          evidence={evidence}
          busy={saving}
          onSubmit={(e) => {
            e.preventDefault();
            const form = e.currentTarget;
            const data = new FormData(form);
            const text = (key: string) => String(data.get(key) ?? "").trim();
            const draft = {
              symbol,
              horizon: period,
              title: text("title"),
              thesis: text("thesis"),
              counter: text("counter"),
              evidence: text("evidence"),
              opposing: text("opposing"),
              references: useResearchDrafts.getState().bySymbol[draftKey(symbol, period)]?.sources?.map((s) => s.id) ?? [],
              deadline: text("deadline") || null,
            };
            const key = draftKey(symbol, period);
            const saved = useResearchDrafts.getState().bySymbol[key];
            void act(
              (t) => researchNotesApi.create(t, draft),
              "已存入个人档案",
              () => {
                const drafts = useResearchDrafts.getState();
                if (drafts.bySymbol[key] !== saved) return;
                drafts.remove(key);
                if (useTerminalStore.getState().activeSymbol !== symbol) return;
                reset();
                setFilter(period === "general" ? "all" : period);
                onView("mine");
              }
            );
          }}
        />
      </div>
      {view !== "compose" &&
        (!token ? (
          <div className="space-y-4 py-10 text-center">
            <LockKeyhole className="mx-auto text-optic" />
            <p>登录后查看研究档案、跟踪任务与圈内分享</p>
            <button className={researchPrimary} onClick={() => gate("仅成员可访问研究档案")}>
              登录
            </button>
          </div>
        ) : (
          <>
            {view === "circle" && (
              <div role="group" aria-label="分享列表" className="mb-3 flex rounded-lg bg-app p-1">
                <button className="desk-button flex-1" aria-pressed={!mine} onClick={() => setMine(false)}>
                  圈内动态
                </button>
                <button className="desk-button flex-1" aria-pressed={mine} onClick={() => setMine(true)}>
                  我的分享
                </button>
              </div>
            )}
            {view === "circle" ? (
              hiddenIdentity ? (
                <p className="text-ink2">隐私遮挡已开启，暂不显示成员分享记录。</p>
              ) : mine ? (
                <MyShares revoke={(id, expected) => share(id, null, undefined, expected)} busy={saving} />
              ) : (
                <CircleFeed mine={() => setMine(true)} />
              )
            ) : (
              <>
                <div className="mb-3 flex items-center justify-between gap-2 text-ink2">
                  <p className="leading-5">
                    {view === "tasks" ? "按收盘快照核对，优先复查到期判断。停用后保留原记录。" : "仅自己可见 · 各周期独立存档"}
                  </p>
                  <button className="desk-button" title="刷新档案" aria-label="刷新档案" onClick={() => void book.refetch()}>
                    <RefreshCw size={14} className={book.isFetching ? "animate-spin" : ""} />
                  </button>
                </div>
                {focus ? (
                  <div className="mb-3 flex items-center gap-2 rounded-xl bg-optic/10 px-3 py-2">
                    <span>{view === "tasks" ? "消息中的判断" : "已定位到这份档案"}</span>
                    <Link
                      className="ml-auto text-optic"
                      href={view === "tasks" ? "/research?tab=tasks" : "/research?tab=mine&symbol=" + symbol}
                      replace
                    >
                      {view === "tasks" ? "查看全部跟踪" : "查看全部档案"}
                    </Link>
                  </div>
                ) : (
                  !!own.length && (
                    <div className="mb-3 flex flex-wrap items-center gap-x-2 gap-y-1">
                      <div role="group" aria-label="筛选研究周期" className="inline-flex rounded-lg bg-app p-1">
                        {(["all", ...horizons] as const).map((h) => (
                          <button
                            type="button"
                            key={h}
                            className="desk-button"
                            aria-pressed={h === filter}
                            onClick={() => setFilter(h)}
                          >
                            {h === "all" ? "全部" : periods[h]}
                          </button>
                        ))}
                      </div>
                      <button
                        className="desk-button ml-auto"
                        aria-pressed={currentOnly}
                        onClick={() => setCurrentOnly(!currentOnly)}
                      >
                        只看 <span className="font-mono-num">{symbol.split(".")[0]}</span>
                      </button>
                    </div>
                  )
                )}
                {!focus && (own.length > 1 || searched) && (
                  <FindArchive
                    count={notes.length}
                    value={criteria}
                    set={(value) => {
                      change(value);
                      limit(20);
                    }}
                  />
                )}
                {book.isError && (
                  <p role="alert" className="text-gold">
                    档案暂时无法更新，请点击刷新重试。
                  </p>
                )}
                {book.isPending && <p className="text-ink2">正在读取研究档案…</p>}
                {!book.isError && !book.isPending && !notes.length && (
                  <div className="grid justify-items-center gap-3 py-12 text-ink2">
                    <Archive size={26} />
                    {focus ? (
                      <p>这条记录已不可用，请返回完整列表。</p>
                    ) : filtered && own.length ? (
                      <>
                        <p>当前筛选下暂无记录</p>
                        <button
                          className="desk-button !text-optic"
                          onClick={() => {
                            reset();
                            setFilters({ bookScope: "all", bookPeriod: null });
                          }}
                        >
                          清除筛选
                        </button>
                      </>
                    ) : (
                      <>
                        <p>{view === "tasks" ? "在个人档案里选择一项判断，开始跟踪。" : "写下第一条判断和推翻它的条件。"}</p>
                        <button
                          className="desk-button !text-optic"
                          onClick={() => (view === "mine" ? openStock(symbol) : onView("mine"))}
                        >
                          {view === "mine" ? "写研究笔记" : "查看个人档案"}
                          <ArrowRight size={14} />
                        </button>
                      </>
                    )}
                  </div>
                )}
                {notes.slice(0, count).map((note) => (
                  <article
                    key={note.id}
                    data-research-symbols={note.symbol}
                    className="mb-3 space-y-2 rounded-xl bg-app/60 p-3.5"
                  >
                    <div className="flex flex-wrap items-center gap-2 text-ink2">
                      {note.current_name && (
                        <strong className="text-ink1" title="当前股票简称">
                          {note.current_name}
                        </strong>
                      )}
                      <button
                        className="font-mono-num text-optic"
                        data-preview-symbol={note.symbol}
                        data-stock-name={note.current_name || undefined}
                        onClick={() => openStock(note.symbol, note.horizon ?? "general")}
                      >
                        {note.symbol.split(".")[0]} ↗
                      </button>
                      <span className="rounded-md bg-subtle px-2 py-1">{periods[note.horizon ?? "general"]}</span>
                      <span className="text-optic">{labels[note.state ?? "new"]}</span>
                      <time className="font-mono-num">{shanghaiDay(note.updated_at ?? note.created_at)}</time>
                      <span>第 {note.revision ?? 1} 版</span>
                      {note.shared && <span className="ml-auto text-optic">摘要已分享</span>}
                    </div>
                    <h3 className="break-words text-[15px] font-semibold">{note.title}</h3>
                    <ArchiveText key={note.revision} note={note} />
                    {note.deadline && (
                      <p className="flex items-center gap-1.5 text-ink2">
                        <Clock3 size={13} />
                        复核日期 <time>{note.deadline}</time>
                      </p>
                    )}
                    <CheckHistory note={note} />
                    <div className="flex flex-wrap gap-1">
                      <ThesisVersions note={note} />
                      <button
                        className="desk-button"
                        onClick={() =>
                          study({
                            symbols: [note.symbol],
                            focus: note.symbol,
                            source: "个人档案 · 第 " + (note.revision ?? 1) + " 版",
                            question: "核对这条判断的证据、反证与失效条件。",
                            ...challengeBackground(note),
                            challenge: true,
                            period: periods[note.horizon ?? "general"],
                          })
                        }
                      >
                        挑战判断
                      </button>
                      <ReturnToReplay note={note} />
                      <PlanButton note={note}>制定预案</PlanButton>
                      <button className="desk-button" disabled={saving} onClick={() => follow(note)}>
                        <BellRing size={14} />
                        {note.tracking?.active ? "停止跟踪" : note.tracking ? "恢复跟踪" : "开始跟踪"}
                      </button>
                      <button
                        className="desk-button"
                        onClick={() =>
                          useTerminalStore
                            .getState()
                            .openFullWatch(note.symbol, { rightTab: "copilot", question: followUp(note) })
                        }
                      >
                        向副驾驶追问
                      </button>
                      <button
                        className="desk-button"
                        disabled={saving || hiddenIdentity}
                        title={hiddenIdentity ? "请先关闭身份遮挡" : undefined}
                        onClick={() => (note.shared ? share(note.id, null, undefined, note.share_id) : setSharing(note.id))}
                      >
                        <Share2 size={14} />
                        {note.shared ? "撤回分享" : "分享摘要"}
                      </button>
                    </div>
                    {note.shared && !hiddenIdentity && (
                      <details className="text-ink2">
                        <summary className="cursor-pointer">查看已分享内容</summary>
                        <p className="mt-1 break-words">
                          {note.share_members?.length ? "指定成员 · " + note.share_members.join("、") : "所有圈内成员"}
                        </p>
                        <p className="mt-2 break-words leading-5">
                          {note.shared.title} · {note.shared.summary}
                        </p>
                      </details>
                    )}
                    {!hiddenIdentity && sharing === note.id && !note.shared && (
                      <ShareEditor
                        key={owner}
                        busy={saving}
                        cancel={() => {
                          setSharing(null);
                          setError("");
                        }}
                        save={(draft, target) => share(note.id, draft, target)}
                      />
                    )}
                  </article>
                ))}
                {notes.length > count && (
                  <button className="desk-button w-full" onClick={() => limit(count + 20)}>
                    再看 {Math.min(20, notes.length - count)} 份档案
                  </button>
                )}
              </>
            )}
          </>
        ))}
    </div>
  );
}
