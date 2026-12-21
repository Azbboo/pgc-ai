"use client";

import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { BookmarkPlus, X } from "lucide-react";
import Link from "next/link";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { fail } from "@/components/screener/studyModel";
import type { Account, Fill } from "@/components/trade/journal";
import type { AgentEpisodicMemory } from "@/types/tradingAgent";
import { layers, library, uid, useWrite } from "./client";

type Lesson = {
  title: string;
  text: string;
  error: boolean;
  symbol?: string;
  automatic?: boolean;
};

function ReviewLesson({ initial, close }: { initial: Lesson; close: () => void }) {
  const [key] = useState(uid);
  const [category, setCategory] = useState(initial.error ? "mistake" : "learning");
  const [content, setContent] = useState(initial.text);
  const [symbol, setSymbol] = useState(initial.symbol ?? "");
  const [saved, setSaved] = useState(false);
  const save = useWrite(library.updateMemory, () => setSaved(true));
  const ready = content.trim().length > 0 && content.length <= 1200;
  return (
    <Dialog.Portal>
      <Dialog.Overlay className="fixed inset-0 z-[132] bg-black/55 backdrop-blur-sm" />
      <Dialog.Content
        className="pgc-pop-in fixed left-1/2 top-1/2 z-[133] grid max-h-[92dvh] w-[min(450px,94vw)] -translate-x-1/2 -translate-y-1/2 gap-4 overflow-y-auto rounded-card bg-panel p-5 text-xs leading-5 text-ink1 shadow-2xl"
        onPointerDownOutside={(e) => e.preventDefault()}
        onEscapeKeyDown={(e) => {
          if (save.isPending) e.preventDefault();
        }}
      >
        <div className="flex items-center justify-between gap-2">
          <Dialog.Title className="text-[15px] font-semibold">
            {saved ? "已保存，等待核对" : "整理为记忆"}
          </Dialog.Title>
          <Dialog.Close
            disabled={save.isPending}
            aria-label="关闭记忆草稿"
            className="desk-button max-sm:!h-11"
          >
            <X size={16} />
          </Dialog.Close>
        </div>
        <Dialog.Description className="text-ink2">
          {initial.automatic
            ? "参谋案例先存为待核实推测。核实后可到「记忆与纪律」改为本人陈述，逐条确认。"
            : "只保存下方文字及适用范围。确认前不会用于研究或纪律提醒，原始复盘保持不变。"}
        </Dialog.Description>
        {saved ? (
          <>
            <p className="max-h-64 overflow-auto whitespace-pre-wrap break-words rounded-subtle bg-subtle p-3">
              {content}
            </p>
            <div className="flex justify-end gap-3">
              <button className="desk-button max-sm:!h-11" onClick={close}>
                留在这里
              </button>
              <Link
                className="desk-button max-sm:!h-11 !text-optic"
                onClick={close}
                href="/agent?mode=memory"
              >
                查看记忆与纪律
              </Link>
            </div>
          </>
        ) : (
          <form
            className="grid min-w-0 gap-4"
            onSubmit={(e) => {
              e.preventDefault();
              if (!ready || save.isPending) return;
              save.mutate({
                key,
                category,
                symbol: symbol || null,
                content: content.trim(),
                revision: 0,
                evidence_kind: initial.automatic ? "hypothesis" : "member",
              });
            }}
          >
            <fieldset className="grid min-w-0 gap-4" disabled={save.isPending}>
              <div className="flex flex-wrap gap-2">
                <label className="grid flex-1 gap-1.5 text-ink2">
                  类别
                  <PrecisionSelect
                    variant="field"
                    value={category}
                    size="md"
                    onChange={setCategory}
                    options={(["learning", "mistake", "decision", "principle"] as const)
                      .filter((k) => !initial.automatic || k !== "principle")
                      .map((k) => [k, layers[k]] as const)}
                  />
                </label>
                <label className="grid flex-1 gap-1.5 text-ink2">
                  适用范围
                  <PrecisionSelect
                    variant="field"
                    value={symbol}
                    size="md"
                    onChange={setSymbol}
                    options={[
                      ...(initial.symbol ? [[initial.symbol, `仅 ${initial.symbol.slice(0, 6)}`] as const] : []),
                      ["", "所有股票"],
                    ]}
                  />
                </label>
              </div>
              <label className="grid gap-2 text-ink2">
                <span className="break-words">{initial.title}</span>
                <textarea
                  aria-label="待保存的记忆"
                  className="w-full rounded-subtle bg-subtle p-3 text-sm leading-6 text-ink1"
                  rows={5}
                  value={content}
                  onChange={(e) => setContent(e.target.value)}
                  required
                />
                <span className={"font-mono-num " + (content.length > 1200 ? "text-gold" : "")}>
                  {content.length} / 1200 字{content.length > 1200 && "，请缩短文字"}
                </span>
              </label>
              {save.isError && (
                <p role="alert" className="text-gold">
                  {fail(save.error)}
                </p>
              )}
              <div className="flex justify-end gap-3">
                <Dialog.Close type="button" className="desk-button max-sm:!h-11">
                  放弃草稿
                </Dialog.Close>
                <button
                  type="submit"
                  className="desk-button max-sm:!h-11 !bg-optic/15 !text-optic"
                  disabled={!ready}
                >
                  保存待确认
                </button>
              </div>
            </fieldset>
          </form>
        )}
      </Dialog.Content>
    </Dialog.Portal>
  );
}

function SaveLesson({ lesson }: { lesson: Lesson }) {
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const hidden = useTerminalStore((s) => s.hideResearch || s.hideSymbols);
  const [draft, setDraft] = useState<{ owner: string; value: Lesson }>();
  if (!owner || hidden) return null;
  return (
    <Dialog.Root
      open={draft?.owner === owner}
      onOpenChange={(open) => setDraft(open ? { owner, value: lesson } : undefined)}
    >
      <Dialog.Trigger
        type="button"
        className="inline-flex min-h-8 max-sm:min-h-11 items-center gap-1.5 text-xs text-optic"
      >
        <BookmarkPlus size={13} />
        整理为记忆
      </Dialog.Trigger>
      {draft?.owner === owner && <ReviewLesson initial={draft.value} close={() => setDraft(undefined)} />}
    </Dialog.Root>
  );
}

export function FillLesson({ fill, account }: { fill: Fill; account: Account }) {
  const body = (fill.lesson || fill.note || "").trim();
  if (!body) return null;
  const title = [account === "actual" ? "成交复盘" : "模拟复盘", fill.at.slice(0, 10), fill.name].join(" · ");
  return (
    <SaveLesson lesson={{ title, text: title + "\n" + body, symbol: fill.symbol, error: !!fill.mistake }} />
  );
}

export function AgentLesson({ item }: { item: AgentEpisodicMemory }) {
  const title = [item.scope === "PLATFORM" ? "公开案例" : "个人案例", item.trade_date]
    .filter(Boolean)
    .join(" · ");
  return (
    <SaveLesson
      lesson={{
        title,
        text: [title, item.title, item.lesson_text].join("\n"),
        automatic: true,
        error: item.lesson_type === "MISTAKE",
      }}
    />
  );
}
