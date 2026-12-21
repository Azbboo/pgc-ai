"use client";

import { composing } from "@/lib/composition";
import { useRef, useLayoutEffect } from "react";
import {
  ArrowDownLeft,
  ChartSpline,
  Files,
  FolderPlus,
  Library,
  Lock,
  SearchCheck,
  Send,
  Square,
  Star,
} from "lucide-react";
import { fmtPct, fmtPrice, safeNum } from "@/lib/formatters";
import type { AgentPickItem } from "@/types/tradingAgent";
import { gradeCls, gradeTitle, shortCode } from "./warRoomFormat";

const icons = [ChartSpline, SearchCheck, Files, Library];

export function AdvisorIdeas({ name, insert }: { name: string; insert: (text: string) => void }) {
  const prompts = name
    ? [
        ["量价变化", "核对" + name + "最近的量价变化，哪些信号互相矛盾？"],
        ["反向证据", "哪些证据可以推翻对" + name + "的判断？还缺什么数据？"],
        ["事件核验", "梳理与" + name + "直接相关的事件和来源，标注时间和影响。"],
        ["风险复盘", "对照历史复盘，核对" + name + "的拥挤度和异动风险。"],
      ]
    : [
        ["盘面变化", "核对最新交易日的涨跌分布和情绪，哪些行业有跟涨？"],
        ["主线筛选", "按明确的事件依据筛出值得跟踪的股票，逐只说明反方理由。"],
        ["事件核验", "近期新公告里，哪些信息可能改变原来的判断？请标记出处。"],
        ["风险复盘", "对照历史同阶段的复盘，哪些风险需要进一步验证？"],
      ];
  return (
    <div className="mx-auto max-w-md space-y-4 px-2 pt-[clamp(14px,7vh,72px)]">
      <h3 className="text-lg font-semibold tracking-tight text-ink1">
        {name ? "从 " + name + " 的哪一点开始？" : "今天想核对什么？"}
      </h3>
      <div className="space-y-1.5">
        {prompts.map(([label, question], i) => {
          const Icon = icons[i];
          return (
            <button
              key={label}
              type="button"
              onClick={() => insert(question)}
              className="group flex w-full items-center gap-3 rounded-subtle bg-subtle/60 p-3 text-left transition-colors hover:bg-subtle"
            >
              <Icon size={18} className="shrink-0 text-optic" />
              <span className="grid flex-1 gap-1">
                <strong className="text-[13px] font-medium text-ink1">{label}</strong>
                <span className="text-xs leading-5 text-ink2">{question}</span>
              </span>
              <ArrowDownLeft size={16} className="shrink-0 text-ink2 group-hover:text-optic" />
            </button>
          );
        })}
      </div>
      <p className="text-ink2">点击带入提问框，可修改后发送。</p>
    </div>
  );
}

export function AdvisorComposer({
  authenticated,
  name,
  streaming,
  text,
  change,
  send,
  stop,
  login,
}: {
  authenticated: boolean;
  name: string;
  streaming: boolean;
  text: string;
  change: (text: string) => void;
  send: () => void;
  stop: () => void;
  login: () => void;
}) {
  const ref = useRef<HTMLTextAreaElement>(null);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = el.scrollHeight + "px";
  }, [text]);
  const length = Array.from(text.trim()).length;
  const valid = length > 0 && length <= 800 && !streaming;
  if (!authenticated)
    return (
      <div className="m-3 flex flex-wrap items-center gap-2 rounded-subtle bg-subtle px-3 py-3 text-xs">
        <Lock size={14} className="text-optic" />
        登录后可继续提问，问题按股票保留。
        <button type="button" onClick={login} className="desk-button ml-auto !bg-optic !text-[var(--control-ink)] hover:brightness-105">
          登录 / 注册
        </button>
      </div>
    );
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        if (valid) send();
      }}
      className="m-3 mt-1 shrink-0 rounded-subtle bg-subtle px-3.5 py-3 focus-within:ring-1 focus-within:ring-optic/60"
    >
      {!!name && !streaming && !text.trim() && (
        <div className="mb-1.5 flex flex-wrap items-center gap-1">
          {[
            ["起草预案", "生成独立预案"],
            ["五格计划", "生成五格计划"],
            ["防守提醒", "生成止损提醒"],
          ].map(([label, question]) => (
            <button
              type="button"
              key={label}
              className="desk-button !rounded-subtle bg-panel/75 !text-[11px]"
              onClick={() => {
                change(question);
                ref.current?.focus();
              }}
            >
              {label}
            </button>
          ))}
        </div>
      )}
      <textarea
        ref={ref}
        rows={2}
        value={text}
        aria-label="向交易参谋提问"
        aria-invalid={length > 800}
        placeholder={name ? "围绕 " + name + " 继续提问…" : "输入股票、题材或要验证的判断…"}
        onChange={(e) => change(e.target.value)}
        onKeyDown={(e) => {
          if (
            e.key === "Enter" &&
            !composing(e.nativeEvent) &&
            !e.shiftKey &&
            (e.metaKey || e.ctrlKey || matchMedia("(pointer: fine)").matches)
          ) {
            e.preventDefault();
            if (valid) e.currentTarget.form?.requestSubmit();
          }
        }}
        className="block max-h-[min(24dvh,160px)] min-h-10 w-full resize-none bg-transparent text-[13px] leading-5 text-ink1 !outline-none placeholder:text-ink2"
      />
      <div className="mt-2 flex items-center gap-2">
        <span className="hidden text-[11px] text-ink2 sm:inline">回车发送 · 换行请按 ⇧ 回车</span>
        <span className={"font-mono-num ml-auto text-[11px] " + (length > 800 ? "text-gold" : "text-ink2")}>
          {length > 650 && length + " / 800"}
        </span>
        {streaming ? (
          <button type="button" onClick={stop} className="desk-button bg-up/15 !text-up">
            <Square size={14} className="fill-current" />
            停止
          </button>
        ) : (
          <button
            type="submit"
            disabled={!valid}
            className="desk-button !bg-optic !px-3 !text-[var(--control-ink)] hover:brightness-105 disabled:opacity-50"
          >
            <Send size={14} />
            发送
          </button>
        )}
      </div>
    </form>
  );
}

export function AdvisorPicks({
  picks,
  inspect,
  add,
}: {
  picks: AgentPickItem[];
  inspect: (pick: AgentPickItem) => void;
  add: (pick: AgentPickItem, action: "ADD_RESEARCH_POOL" | "ADD_WATCHLIST") => void;
}) {
  return (
    <section className="space-y-1.5 pt-2">
      <h4 className="font-medium text-ink2">本次筛选 · 点击股票核对依据</h4>
      {picks.map((p) => {
        const px = safeNum(p.quant_facts?.price);
        const pct = safeNum(p.quant_facts?.pct_chg, NaN);
        return (
          <div key={p.pick_id} className="flex flex-wrap items-center gap-1.5 rounded-subtle bg-subtle/70 p-2">
            <button
              type="button"
              onClick={() => inspect(p)}
              className="flex min-h-9 flex-wrap items-center gap-1.5 rounded-subtle px-1 font-semibold text-ink1 hover:bg-panel"
            >
              <span className={"rounded-subtle px-1.5 py-1 text-[11px] " + gradeCls(p.grade)}>
                {gradeTitle(p.grade)}
              </span>
              {p.name} <span className="font-mono-num text-ink2">{shortCode(p.symbol)}</span>
              <time className="font-mono-num text-[11px] text-ink2">{p.trade_date?.slice(5)}</time>
              {px > 0 && <span className="font-mono-num">{fmtPrice(px)}</span>}
              {Number.isFinite(pct) && (
                <span className={"font-mono-num " + (!pct ? "text-ink2" : pct > 0 ? "text-up" : "text-down")}>
                  {fmtPct(pct)}
                </span>
              )}
            </button>
            <button
              type="button"
              className="desk-button ml-auto !text-optic"
              onClick={() => add(p, "ADD_RESEARCH_POOL")}
            >
              <FolderPlus size={14} />
              加待买预案
            </button>
            <button type="button" className="desk-button" onClick={() => add(p, "ADD_WATCHLIST")}>
              <Star size={14} className="text-gold" />
              加自选
            </button>
          </div>
        );
      })}
    </section>
  );
}
