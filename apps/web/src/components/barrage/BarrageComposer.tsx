"use client";

import { UsMarketAccessContext } from "@/hooks/usePublicConfig";
import { useContext, useEffect, useRef, useState, type KeyboardEvent } from "react";
import { Send, X } from "lucide-react";
import type { ApiBarrageMention, ApiBarragePostRequest } from "@pgc-ai/api-contract";
import { api } from "@/lib/api";
import { barrageApi } from "@/lib/barrageApi";
import { composing } from "@/lib/composition";
import { ApiError } from "@/lib/httpClient";
import { usApi } from "@/lib/usApi";
import { useBarrageStore } from "@/stores/useBarrageStore";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { askToLogin, localTime, userStances } from "./BarrageParts";
import styles from "./Barrage.module.css";

type PostStance = NonNullable<ApiBarragePostRequest["stance"]>;

function useSuggestions(query: string | undefined) {
  const canAccessUsMarket = useContext(UsMarketAccessContext);
  const universe = useTerminalStore((s) => s.usUniverse);
  const [domestic, setDomestic] = useState<{ query: string; hits: ApiBarrageMention[] }>();
  const open = query !== undefined;
  useEffect(() => {
    if (!canAccessUsMarket || !open || universe.length) return;
    let active = true;
    usApi.universe().then((rows) => {
      if (active) useTerminalStore.getState().setUsUniverse(rows);
    }).catch(() => {});
    return () => { active = false; };
  }, [universe.length, open, canAccessUsMarket]);
  useEffect(() => {
    if (query === undefined) return;
    let active = true;
    const timer = window.setTimeout(() => {
      api.marketSearch(query, 5).then((rows) => {
        if (active) setDomestic({ query, hits: rows.map(({ symbol, name }) => ({ symbol, name, market: "CN_A" })) });
      }).catch(() => { if (active) setDomestic({ query, hits: [] }); });
    }, 140);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [query]);
  if (!open) return [];
  const us = !canAccessUsMarket ? [] : universe.filter((row) => row.enabled !== false &&
    (row.symbol + " " + row.name_cn).toLowerCase().includes(query.toLowerCase()))
    .map(({ symbol, name_cn }) => ({ symbol, name: name_cn, market: "US" as const }));
  const cn = domestic?.query === query ? domestic.hits : [];
  return [...us.slice(0, 3), ...cn, ...us.slice(3)].slice(0, 6);
}

export function BarrageComposer() {
  const signedIn = useAuthStore((s) => !!s.authUser);
  const enabled = useBarrageStore((s) => s.enabled);
  const until = useBarrageStore((s) => s.mutedUntil);
  const reason = useBarrageStore((s) => s.muteReason);
  useEffect(() => {
    if (!until) return;
    const delay = Date.parse(until) - Date.now();
    if (!Number.isFinite(delay)) return;
    const timer = window.setTimeout(() => {
      if (useBarrageStore.getState().mutedUntil === until) useBarrageStore.setState({ mutedUntil: null, muteReason: "" });
    }, Math.max(0, delay));
    return () => window.clearTimeout(timer);
  }, [until]);

  return (
    <footer className="shrink-0 border-t border-hairline bg-rail p-3 text-xs">
      {!enabled ? <p role="status" className="text-center text-gold">全站弹幕当前已暂停</p> :
        !signedIn ? <button type="button" onClick={askToLogin}
          className="w-full rounded-xl bg-optic/10 py-2 font-semibold text-optic">登录参与互动</button> :
        until || reason ? (
          <div className="break-words text-gold" role="status">
            {until ? <>禁言至 <time className="font-mono-num tabular-nums">{localTime(until, true)}</time></> : "永久禁言"}
            {reason && <p className="mt-1 text-ink2">{reason}</p>}
          </div>
        ) : <MessageInput />}
      <p className="mt-2 text-center text-[11px] text-ink2">实时交流仅供观点碰撞，不构成投资建议</p>
    </footer>
  );
}

export function MessageInput() {
  const [stance, setStance] = useState<PostStance>("CHAT");
  const [anonymous, setAnonymous] = useState(false);
  const [stock, setStock] = useState<ApiBarrageMention>();
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [cursor, setCursor] = useState(0);
  const [error, setError] = useState("");
  const input = useRef<HTMLInputElement>(null);
  const market = useTerminalStore((s) => s.marketMode);
  const symbol = useTerminalStore((s) => s.marketMode === "US" ? s.usSelectedSymbol : s.activeSymbol);
  const name = useTerminalStore((s) => market === "US"
    ? s.usUniverse.find((row) => row.symbol === symbol)?.name_cn
    : s.recentSymbols.find((row) => row.symbol === symbol)?.name || s.watchlistItems.find((row) => row.symbol === symbol)?.name);
  const query = text.match(/\$([^\s$]*)$/)?.[1];
  const choices = useSuggestions(query);
  const search = query !== undefined;

  function edit(next: string) {
    setText(next.slice(0, 60));
    setCursor(0);
    setError("");
  }
  function attach(next: ApiBarrageMention) {
    setStock(next);
    if (search) edit(text.slice(0, text.lastIndexOf("$")));
    input.current?.focus();
  }
  async function send() {
    const content = text.trim();
    if (busy || !content) return;
    const { generation, authUser } = useAuthStore.getState();
    if (!authUser) return askToLogin();
    const { channelScope } = useBarrageStore.getState();
    const channel = channelScope === "FOLLOW" ? market : channelScope;
    setBusy(true);
    setError("");
    try {
      const item = await barrageApi.postMessage({
        content, channel, stance, symbol: stock?.symbol, is_anonymous: anonymous,
      });
      if (generation !== useAuthStore.getState().generation) return;
      useBarrageStore.getState().pushIncoming(item, useTerminalStore.getState().activeView !== "replay");
      edit("");
      setStock(undefined);
    } catch (err) {
      setError(err instanceof ApiError && err.status === 429 ? "发言太快，请稍后再试" :
        err instanceof ApiError && err.status === 422 ? "请检查内容或所选标的" : "未能发送，请稍后重试");
      if (err instanceof ApiError && err.status === 403) useBarrageStore.setState({ feedError: true });
    } finally {
      setBusy(false);
    }
  }
  function keydown(e: KeyboardEvent<HTMLInputElement>) {
    if (composing(e.nativeEvent)) return;
    if (choices.length && (e.key === "ArrowDown" || e.key === "ArrowUp")) {
      e.preventDefault();
      setCursor((cursor + (e.key === "ArrowDown" ? 1 : -1) + choices.length) % choices.length);
    }
    if (e.key === "Enter") {
      e.preventDefault();
      if (choices[cursor]) attach(choices[cursor]);
      else if (!search) void send();
    }
  }

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        <button type="button" disabled={!symbol || busy} onClick={() => attach({ symbol, name: name || symbol, market })}
          className="rounded-full border border-hairline bg-panel px-2.5 py-1 text-ink2 hover:text-optic">附带当前股</button>
        {stock && (
          <button type="button" aria-label={"取消附带" + stock.name} disabled={busy} onClick={() => setStock(undefined)}
            className="inline-flex max-w-[45%] items-center gap-1 rounded-full bg-optic/10 px-2 py-1 text-optic">
            <span className="truncate">{stock.name}</span><X size={12} />
          </button>
        )}
        <label className="ml-auto flex items-center gap-1 text-ink2">
          <input type="checkbox" className="accent-optic" checked={anonymous} disabled={busy}
            onChange={(e) => setAnonymous(e.target.checked)} />匿名发言
        </label>
      </div>
      <div className="flex items-center justify-between gap-1">
        <div className="inline-flex rounded-xl bg-subtle p-0.5" role="group" aria-label="发言立场">
          {(Object.keys(userStances) as PostStance[]).map((key) => {
            const meta = userStances[key];
            const Icon = meta.icon;
            return (
              <button key={key} type="button" className={styles.pill} disabled={busy} title={meta.title}
                aria-pressed={key === stance} onClick={() => setStance(key)}>
                <Icon size={12} strokeWidth={2.3} className={meta.iconClass} aria-hidden="true" />
                {meta.label}
              </button>
            );
          })}
        </div>
        <button type="button" className="shrink-0 px-1 py-1.5 font-semibold text-optic" disabled={busy || text.length >= 60}
          onClick={() => { if (!search) edit(text + "$"); input.current?.focus(); }}>$ 选股</button>
      </div>
      <div className="relative flex items-center gap-2 rounded-xl border border-line-strong bg-panel px-1.5 py-1.5 transition-[border-color,box-shadow] focus-within:border-optic focus-within:ring-2 focus-within:ring-optic/15">
        {search && (
          <div id="barrage-suggestions" role="listbox" aria-label="选择标的"
            className="desk-scroll absolute inset-x-0 bottom-full z-10 mb-1 max-h-[32dvh] overflow-y-auto rounded-xl border border-line-strong bg-panel p-1 shadow-lg">
            {choices.map((choice, i) => (
              <button key={choice.symbol} id={"barrage-option-" + i} role="option" aria-selected={i === cursor}
                type="button" onClick={() => attach(choice)} onMouseDown={(event) => event.preventDefault()}
                className="flex w-full items-center gap-2 rounded-lg px-2 py-2 hover:bg-subtle aria-selected:bg-optic/10">
                {choice.name}<span className="font-mono-num ml-auto tabular-nums text-ink2">{choice.symbol}</span>
              </button>
            ))}
            {!choices.length && <p className="p-2 text-ink2">{query ? "暂无匹配标的" : "输入简称、代码或拼音"}</p>}
          </div>
        )}
        <input ref={input} value={text} aria-label="弹幕内容" placeholder="说说你的看法…" maxLength={60}
          role="combobox" aria-expanded={search} aria-autocomplete="list"
          aria-controls={search ? "barrage-suggestions" : undefined}
          aria-activedescendant={choices[cursor] ? "barrage-option-" + cursor : undefined}
          className="h-8 min-w-0 flex-1 bg-transparent pl-1.5 text-[13px] text-ink1 outline-none" readOnly={busy}
          onChange={(e) => edit(e.target.value)} onKeyDown={keydown} />
        <span className="font-mono-num text-[11px] tabular-nums text-ink2">{text.length}/60</span>
        <button type="button" onClick={send} disabled={busy || !text.trim()}
          className="inline-flex h-8 shrink-0 items-center gap-1 rounded-lg bg-optic/15 px-3 font-semibold text-optic hover:bg-optic/20">
          <Send size={13} />发送
        </button>
      </div>
      {error && <p role="alert" className="text-statusDanger">{error}</p>}
    </div>
  );
}
