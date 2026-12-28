"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Building2, ChevronDown, ChevronUp, EyeOff, Lock, MessageSquareText } from "lucide-react";
import {
  fetchStockLiveEnrichment,
  stockEnrichmentQueryKey,
  type HolderTag,
  type StockLiveEnrichmentResponse,
  type Top10FloatHolderItem,
} from "@/lib/liveEnrichmentApi";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";

interface Props {
  symbol: string;
  stockName?: string;
  asOfDay?: string | null;
  initialTab?: SubTab;
}

type SubTab = "holders" | "qa";

const QA_COLLAPSED_COUNT = 5;
const QA_EXPAND_CHAR_THRESHOLD = 48;

function holderTagMeta(tag?: HolderTag): { label: string; cls: string } | null {
  if (tag === "state") return { label: "国家队", cls: "border-gold/50 bg-gold/15 text-gold" };
  if (tag === "institution") return { label: "机构", cls: "border-optic/40 bg-optic/10 text-optic" };
  if (tag === "individual") return { label: "个人", cls: "border-purpleWarn/40 bg-purpleWarn/10 text-purpleWarn" };
  return null;
}

function changeBadgeCls(label?: string | null): string {
  const txt = String(label || "");
  if (txt.includes("新进")) return "border-up/50 bg-up/15 text-up";
  if (txt.includes("增")) return "border-up/40 bg-up/10 text-up";
  if (txt.includes("减")) return "border-down/40 bg-down/10 text-down";
  return "border-hairline bg-subtle text-ink2";
}

function formatRatio(val?: number | null): string {
  if (typeof val !== "number" || !Number.isFinite(val)) return "—";
  return `${val.toFixed(2)}%`;
}

function formatSharesWan(val?: number | null): string {
  if (typeof val !== "number" || !Number.isFinite(val) || val <= 0) return "";
  if (val >= 1e8) return `${(val / 1e8).toFixed(2)}亿股`;
  if (val >= 1e4) return `${(val / 1e4).toFixed(1)}万股`;
  return `${Math.round(val)}股`;
}

function HolderRow({ item }: { item: Top10FloatHolderItem }) {
  const tag = holderTagMeta(item.tag);
  const sharesText = formatSharesWan(item.hold_shares);
  return (
    <div className="flex items-start justify-between gap-2 rounded bg-subtle/60 px-2 py-1.5 text-[11px]">
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-1">
          <span className="font-mono-num w-4 shrink-0 text-ink2">#{item.rank}</span>
          <span className="truncate font-medium text-ink1" title={item.holder_name}>
            {item.holder_name}
          </span>
        </div>
        <div className="mt-0.5 flex flex-wrap items-center gap-1 pl-5">
          {tag && (
            <span className={`rounded border px-1 py-0 text-[10px] font-semibold ${tag.cls}`}>
              {tag.label}
            </span>
          )}
          {item.change_label && (
            <span className={`rounded border px-1 py-0 text-[10px] font-semibold ${changeBadgeCls(item.change_label)}`}>
              {item.change_label}
            </span>
          )}
          {sharesText && <span className="font-mono-num text-[10px] text-ink2">{sharesText}</span>}
        </div>
      </div>
      <div className="font-mono-num shrink-0 text-right font-semibold text-ink1">
        {formatRatio(item.hold_ratio_pct)}
      </div>
    </div>
  );
}

export function StockHoldersQaCard({ symbol, asOfDay, initialTab = "holders" }: Props) {
  const privacyBlocked = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch);
  const accessToken = useAuthStore((s) => (privacyBlocked ? null : s.accessToken));
  const authUser = useAuthStore((s) => (privacyBlocked ? null : s.authUser));
  const owner = authUser?.user_id ?? null;
  const isLoggedIn = Boolean(accessToken || authUser);
  const canFetch = Boolean(symbol) && !privacyBlocked && isLoggedIn;

  const [tab, setTab] = useState<SubTab>(initialTab);
  const [showAllHolders, setShowAllHolders] = useState(false);
  const [showAllQa, setShowAllQa] = useState(false);
  const [expandedQaIds, setExpandedQaIds] = useState<Record<string, boolean>>({});

  const query = useQuery<StockLiveEnrichmentResponse, Error>({
    queryKey: stockEnrichmentQueryKey(symbol, asOfDay, owner),
    queryFn: ({ signal }) =>
      fetchStockLiveEnrichment(symbol, {
        token: accessToken,
        asOf: asOfDay,
        signal,
      }),
    enabled: canFetch,
    staleTime: 120_000,
    retry: false,
    refetchOnWindowFocus: false,
  });

  if (privacyBlocked) {
    return (
      <div
        data-testid="stock-holders-qa-privacy"
        className="mx-3 rounded-subtle border border-hairline/80 bg-subtle/40 px-3 py-2.5 text-xs text-ink2"
      >
        <div className="flex items-center gap-1.5 font-semibold text-ink1">
          <EyeOff className="h-3.5 w-3.5 text-gold" />
          十大流通股东 · 董秘互动易
        </div>
        <p className="mt-1 text-[11px] text-ink2">隐私遮挡模式已开启，已自动隐藏股东明细与互动易问答内容。</p>
      </div>
    );
  }

  if (!isLoggedIn) {
    return (
      <div
        data-testid="stock-holders-qa-guest"
        className="mx-3 rounded-subtle border border-hairline/80 bg-subtle/40 px-3 py-2.5 text-xs text-ink2"
      >
        <div className="flex items-center gap-1.5 font-semibold text-ink1">
          <Lock className="h-3.5 w-3.5 text-ink2" />
          十大流通股东 · 董秘互动易
        </div>
        <p className="mt-1 text-[11px] text-ink2">登录后可查看最新十大流通股东变动与董秘互动易实锤问答。</p>
      </div>
    );
  }

  const data = query.data?.symbol.toUpperCase() === symbol.toUpperCase() ? query.data : null;
  const holders = data?.top10_holders;
  const qa = data?.interactive_qa;
  const holderItems = holders?.items ?? [];
  const qaItems = qa?.items ?? [];
  const visibleHolders = showAllHolders ? holderItems : holderItems.slice(0, 5);
  const visibleQa = showAllQa ? qaItems : qaItems.slice(0, QA_COLLAPSED_COUNT);

  const toggleQa = (id: string) =>
    setExpandedQaIds((prev) => ({ ...prev, [id]: !prev[id] }));

  return (
    <div data-testid="stock-holders-qa-card" className="px-4 py-3">
      <div className="flex items-center justify-between gap-2">
        <div className="inline-flex rounded border border-hairline bg-subtle p-0.5" role="tablist" aria-label="股东与互动易">
          <button
            type="button"
            role="tab"
            aria-selected={tab === "holders"}
            onClick={() => setTab("holders")}
            className={`inline-flex items-center gap-1 rounded px-2 py-0.5 text-[11px] font-semibold transition-colors ${
              tab === "holders" ? "bg-panel text-ink1 shadow-sm" : "text-ink2 hover:text-ink1"
            }`}
          >
            <Building2 className="h-3 w-3 text-optic" />
            十大流通股东
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === "qa"}
            onClick={() => setTab("qa")}
            className={`inline-flex items-center gap-1 rounded px-2 py-0.5 text-[11px] font-semibold transition-colors ${
              tab === "qa" ? "bg-panel text-ink1 shadow-sm" : "text-ink2 hover:text-ink1"
            }`}
          >
            <MessageSquareText className="h-3 w-3 text-gold" />
            董秘互动易
            {qaItems.length > 0 && (
              <span className="font-mono-num text-[10px] text-ink2">({qaItems.length})</span>
            )}
          </button>
        </div>
        {data?.is_historical && data.as_of && (
          <span className="font-mono-num rounded border border-gold/40 bg-gold/10 px-1.5 py-0.5 text-[10px] text-gold">
            截止 {data.as_of}
          </span>
        )}
      </div>

      {query.isPending && !data ? (
        <div className="py-3 text-center text-[11px] text-ink2">正在载入股东与互动易信息…</div>
      ) : query.isError && !data ? (
        <div className="py-3 text-center text-[11px] text-ink2">暂时无法获取股东与互动易信息</div>
      ) : tab === "holders" ? (
        <div className="mt-2 space-y-1.5">
          {holders?.status === "ok" && holderItems.length > 0 ? (
            <>
              <div className="flex flex-wrap items-center justify-between gap-1 text-[11px] text-ink2">
                <span className="font-mono-num">
                  报告期 {holders.report_date ?? "—"}
                  {holders.announce_date ? ` · 披露 ${holders.announce_date}` : ""}
                </span>
                {typeof holders.total_ratio_pct === "number" && Number.isFinite(holders.total_ratio_pct) && (
                  <span className="font-mono-num font-semibold text-ink1">
                    合计占比 {holders.total_ratio_pct.toFixed(2)}%
                  </span>
                )}
              </div>
              <div className="space-y-1">
                {visibleHolders.map((h) => (
                  <HolderRow key={`${h.rank}-${h.holder_name}`} item={h} />
                ))}
              </div>
              {holderItems.length > 5 && (
                <button
                  type="button"
                  onClick={() => setShowAllHolders((v) => !v)}
                  className="flex w-full items-center justify-center gap-1 rounded border border-hairline/70 py-1 text-[11px] text-optic hover:bg-subtle"
                >
                  {showAllHolders ? "收起股东列表" : `展开全部 ${holderItems.length} 位股东`}
                  {showAllHolders ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
                </button>
              )}
            </>
          ) : (
            <div className="rounded border border-hairline/60 bg-subtle/40 px-2.5 py-2 text-center text-[11px] text-ink2">
              {holders?.status === "historical_unavailable"
                ? holders.note || "该历史日期暂无已披露的十大流通股东快照（历史态不可回溯）"
                : holders?.note || "暂无十大流通股东数据"}
            </div>
          )}
        </div>
      ) : (
        <div className="mt-2 space-y-1.5">
          {qa?.status === "ok" && qaItems.length > 0 ? (
            <>
              {visibleQa.map((item) => {
                const isOpen = Boolean(expandedQaIds[item.qa_id]);
                const answered = Boolean(item.answer.trim());
                const stamp = answered ? item.published_at : item.question_time;
                const canExpand = item.answer.length > QA_EXPAND_CHAR_THRESHOLD || item.answer.includes("\n");
                return (
                  <div
                    key={item.qa_id}
                    className="rounded border border-hairline/70 bg-subtle/50 p-2 text-[11px]"
                  >
                    <div className="flex items-center justify-between gap-2 text-[10px] text-ink2">
                      <span className="rounded bg-gold/15 px-1 font-semibold text-gold">
                        {answered ? "互动易实锤" : "仅已公开提问"}
                      </span>
                      <span className="font-mono-num">{stamp?.slice(0, 19).replace("T", " ") || "—"}</span>
                    </div>
                    <p className="mt-1 font-medium leading-snug text-ink1">
                      <span className="mr-1 text-optic">问:</span>
                      {item.question}
                    </p>
                    {answered ? (
                      <div className="mt-1">
                        <p className={`leading-relaxed text-ink2 ${isOpen ? "" : "line-clamp-2"}`}>
                          <span className="mr-1 font-semibold text-up">答:</span>
                          {item.answer}
                        </p>
                        {canExpand && (
                          <button
                            type="button"
                            onClick={() => toggleQa(item.qa_id)}
                            aria-expanded={isOpen}
                            className="mt-0.5 text-[10px] text-optic hover:underline"
                          >
                            {isOpen ? "收起" : "展开全文"}
                          </button>
                        )}
                      </div>
                    ) : (
                      <p className="mt-1 text-[10px] text-ink2">该截止日期前尚未披露正式回复</p>
                    )}
                  </div>
                );
              })}
              {qaItems.length > QA_COLLAPSED_COUNT && (
                <button
                  type="button"
                  onClick={() => setShowAllQa((v) => !v)}
                  aria-expanded={showAllQa}
                  className="flex w-full items-center justify-center gap-1 rounded border border-hairline/70 py-1 text-[11px] text-optic hover:bg-subtle"
                >
                  {showAllQa ? "收起问答列表" : `展开全部 ${qaItems.length} 条问答`}
                  {showAllQa ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
                </button>
              )}
            </>
          ) : (
            <div className="rounded border border-hairline/60 bg-subtle/40 px-2.5 py-2 text-center text-[11px] text-ink2">
              {qa?.note || "暂无董秘互动易公开问答"}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
