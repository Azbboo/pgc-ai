"use client";

import { canReference, copilotSourceLabel } from "@/lib/researchSource";

import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useStudy } from "@/hooks/useStudy";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { useCopilotDrafts } from "@/stores/copilotDrafts";
import { api } from "@/lib/api";
import type { WarRoomChatTurn } from "./warRoomFormat";

export function AdvisorSymbol({ choose }: { choose: (symbol: string) => void }) {
  const [draft, setDraft] = useState("");
  const [term, setTerm] = useState("");
  useEffect(() => {
    const id = window.setTimeout(() => setTerm(draft.trim()), 180);
    return () => clearTimeout(id);
  }, [draft]);
  const query = useQuery({
    queryKey: ["market", "stock-search", term.toLowerCase()],
    enabled: !!term,
    retry: 0,
    queryFn: () => api.marketSearch(term, 10),
    staleTime: 60_000,
  });
  const current = useTerminalStore((s) => s.activeSymbol);
  const waiting = term !== draft.trim() || query.isPending;
  const exact = query.data?.find((r) => r.code === term || r.symbol === term.toUpperCase());
  return (
    <form
      className="relative flex items-center gap-2"
      onSubmit={(e) => {
        e.preventDefault();
        if (waiting || !term) return;
        if (exact) choose(exact.symbol);
        else if (query.data?.length === 1) choose(query.data[0].symbol);
      }}
    >
      <input
        className="w-36 rounded-subtle bg-subtle px-2.5 py-2 text-xs"
        type="search"
        aria-label="锁定研究股票"
        placeholder="代码、名称或拼音"
        value={draft}
        onChange={(e) => setDraft(e.target.value)}
      />
      {current && (
        <button type="button" className="desk-button" onClick={() => choose(current)}>
          带入 {current.slice(0, 6)}
        </button>
      )}
      {draft.trim() && (
        <div className="absolute left-0 top-[110%] z-10 grid max-h-60 w-56 overflow-y-auto rounded-subtle bg-panel p-2 shadow-xl">
          {waiting ? (
            "正在查找…"
          ) : query.isError ? (
            <button type="button" onClick={() => void query.refetch()}>
              未能读取，重试
            </button>
          ) : query.data?.length ? (
            query.data.map((r) => (
              <button
                className="desk-button justify-between"
                key={r.symbol}
                type="button"
                onClick={() => choose(r.symbol)}
              >
                {r.name} <span className="font-mono-num">{r.code}</span>
              </button>
            ))
          ) : (
            "没有匹配的股票"
          )}
        </div>
      )}
    </form>
  );
}

export function AdvisorBridge({
  symbol,
  input,
  turns,
  busy,
  insert,
}: {
  symbol: string;
  input: string;
  turns: WarRoomChatTurn[];
  busy: boolean;
  insert: (text: string) => void;
}) {
  const study = useStudy();
  const messages = useTerminalStore((s) => s.agentMessages);
  const draft = useCopilotDrafts((s) => s.bySymbol[symbol]);
  const watch = messages.filter(
    (m) => m.symbol === symbol && m.content.trim() && (m.role === "user" || canReference(m))
  );
  if (!symbol) return null;
  const start = () => {
    const question =
      input.trim() ||
      turns.findLast((t) => t.role === "user")?.text ||
      draft ||
      "核对近期表现、资料来源和风险。";
    const excerpt = turns
      .filter((t) => t.text.trim() && (t.role === "user" || canReference(t)))
      .slice(-4)
      .map(
        (t) => (t.role === "user" ? "我" : copilotSourceLabel(t.engineMode) + "（待核验）") + "　" + t.text
      )
      .join("\n");
    study({
      symbols: [symbol],
      focus: symbol,
      question,
      source: "投研对话",
      excerpt,
      returnTo: "/agent?mode=advisor&symbol=" + symbol,
    });
  };
  return (
    <div className="shrink-0 bg-panel px-3 pb-1 text-xs">
      <div className="flex flex-wrap items-center gap-1">
        <button className="desk-button !text-optic" disabled={busy} onClick={start}>
          转为研究任务
        </button>
        {draft && (
          <button
            className="desk-button"
            disabled={busy || !!input.trim()}
            title={draft}
            onClick={() => insert(draft)}
          >
            带入看盘草稿
          </button>
        )}
        <button
          className="desk-button ml-auto"
          onClick={() => useTerminalStore.getState().openFullWatch(symbol, { rightTab: "copilot" })}
        >
          看盘 ↗
        </button>
      </div>
      {!!watch.length && (
        <details className="mb-1 rounded-subtle bg-subtle p-2">
          <summary className="cursor-pointer text-ink2">这只股票的看盘对话 · {watch.length} 条</summary>
          <div className="grid max-h-40 gap-2 overflow-auto py-2">
            {watch.map((m) => (
              <div key={m.id}>
                <p className="text-ink2">
                  {m.agent} · {m.ts}
                </p>
                <p className="whitespace-pre-wrap break-words leading-5">{m.content}</p>
                {m.role === "user" && (
                  <button
                    className="desk-button !text-optic"
                    disabled={busy || !!input.trim()}
                    onClick={() => insert(m.content)}
                  >
                    引用问题
                  </button>
                )}
              </div>
            ))}
          </div>
        </details>
      )}
    </div>
  );
}
