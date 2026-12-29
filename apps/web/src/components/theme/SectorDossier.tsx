"use client";

import { useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { useQuery } from "@tanstack/react-query";
import { ScanSearch, X } from "lucide-react";
import { request } from "@/lib/httpClient";
import type { SectorResonanceItem } from "@/lib/sectorResonanceApi";
import { SectorCases } from "./SectorCases";
import { SectorFacts } from "./SectorFacts";
import { SectorConnections } from "./SectorConnections";
import { decisionUrl, formatTime, type Assessment } from "./decisionFacts";

const tabs = ["判断依据", "板块与事件", "我的复核"] as const;

export function SectorDossier({ row }: { row?: SectorResonanceItem }) {
  const [open, setOpen] = useState(false);
  const [selected, setSelected] = useState<(typeof tabs)[number]>("判断依据");
  const audit = useQuery({
    queryKey: ["theme", "decision", row?.level, row?.sector_code, row?.trade_date],
    enabled: !!row && open,
    queryFn: ({ signal }) => request<Assessment>(decisionUrl(row!), { signal }),
    staleTime: 60_000,
    retry: false,
  });
  const data = audit.data;
  const section = row ? selected : "我的复核";
  return (
    <Dialog.Root open={open} onOpenChange={setOpen}>
      <Dialog.Trigger asChild>
        <button className="desk-button gap-1 text-optic" aria-label="板块复核" title="板块复核">
          <ScanSearch size={15} />
          <span className="hidden sm:inline">复核</span>
        </button>
      </Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay
          aria-hidden={!open || undefined}
          className="pgc-overlay-backdrop fixed inset-0 z-[120] bg-black/50"
        />
        <Dialog.Content
          inert={!open || undefined}
          onClickCapture={(event) => {
            if (!open) {
              event.preventDefault();
              event.stopPropagation();
            }
          }}
          onKeyDownCapture={(event) => {
            if (!open) {
              event.preventDefault();
              event.stopPropagation();
            }
          }}
          onSubmitCapture={(event) => {
            if (!open) {
              event.preventDefault();
              event.stopPropagation();
            }
          }}
          className="pgc-overlay-drawer fixed inset-y-0 right-0 z-[121] flex w-full max-w-[620px] flex-col bg-panel text-xs text-ink1 shadow-2xl sm:inset-y-3 sm:right-3 sm:rounded-card"
        >
          <header className="flex items-center justify-between gap-3 p-5 pb-3">
            <div>
              <Dialog.Title className="text-base font-bold">
                {row ? row.sector_name + " · 复核" : "我的板块复核"}
              </Dialog.Title>
              <Dialog.Description className="mt-1.5 text-[11px] leading-5 text-ink2">
                {row?.trade_date}{" "}
                {data
                  ? data.archived
                    ? " · 收盘归档 " + (data.published_at ? formatTime(data.published_at) : "")
                    : " · 按当日资料复算，暂无原始归档"
                  : row
                    ? " · 核对市场记录"
                    : "追溯判断与当时依据"}
              </Dialog.Description>
            </div>
            <Dialog.Close
              disabled={!open}
              className="grid size-9 shrink-0 place-items-center rounded-full bg-subtle hover:text-optic"
              aria-label="关闭板块复核"
            >
              <X size={16} />
            </Dialog.Close>
          </header>
          {open && row && (
            <nav className="mx-4 flex gap-1 rounded-subtle bg-subtle/75 p-1" aria-label="板块复核视图">
              {tabs.map((title) => (
                <button
                  type="button"
                  disabled={!open}
                  className="h-8 flex-1 rounded-subtle text-ink2 aria-pressed:bg-panel aria-pressed:font-semibold aria-pressed:text-optic"
                  key={title}
                  aria-pressed={section === title}
                  onClick={() => { if (open) setSelected(title); }}
                >
                  {title}
                </button>
              ))}
            </nav>
          )}
          <div
            key={open ? section : "closing"}
            className="min-h-0 flex-1 overflow-auto overscroll-contain px-4 py-5 pb-[calc(1.5rem+env(safe-area-inset-bottom))]"
          >
            {!open ? (
              <p className="text-ink2">正在关闭板块复核…</p>
            ) : row && audit.isPending ? (
              <p className="text-ink2">正在核对交易日和成分记录…</p>
            ) : section === "我的复核" ? (
              <SectorCases data={data} refresh={() => void audit.refetch()} />
            ) : audit.isError || !data ? (
              <button type="button" onClick={() => void audit.refetch()} className="text-optic">
                未读取到当日依据，点击重试
              </button>
            ) : section === "判断依据" ? (
              <SectorFacts data={data} />
            ) : (
              <SectorConnections data={data} />
            )}
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
