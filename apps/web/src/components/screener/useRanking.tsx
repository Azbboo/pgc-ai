"use client";

import { useMemo, useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { SlidersHorizontal, X } from "lucide-react";
import { publishMemberChange } from "@/hooks/useMemberChanges";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { useGuestAuthGate } from "@/hooks/useAuthRedirect";
import { lab, fail, type Ranking } from "./studyModel";

export function useRanking(available: boolean, manualSort: boolean, reset: () => void) {
  const member = useAuthStore((s) => s.authUser?.user_id);
  const owner = member && member !== "user-demo-trader" ? member : "";
  const book = useTerminalStore((s) => s.researchPool);
  const watch = useTerminalStore((s) => s.watchlistItems);
  const privateMode = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch);
  const openGuest = useGuestAuthGate();
  const [open, setOpen] = useState(false);
  const [problem, setProblem] = useState("");
  const [saving, setSaving] = useState(false);
  const client = useQueryClient();
  const allowed = available && !privateMode && Boolean(owner);
  const prefs = useQuery({
    queryKey: ["screen-ranking", owner],
    queryFn: ({ signal }) => lab.preference(signal),
    enabled: allowed,
    refetchOnWindowFocus: "always",
    retry: false,
    gcTime: 0,
  });

  const enabled = allowed && !prefs.isError && !!prefs.data?.enabled;
  const names = useMemo(() => {
    if (!enabled) return [];
    const all = [...watch.map((item) => item.industry), ...book.map((item) => item.ai_summary?.industry)];
    return Array.from(
      new Set(
        all
          .map((n) => n?.trim())
          .filter((n) => n && n.length <= 48 && !["其他", "未分类", "未知", "A股", "--"].includes(n))
      )
    );
  }, [enabled, watch, book]);
  const interests = useMemo(
    () =>
      enabled && !manualSort
        ? new Set(names.filter((name) => !prefs.data?.exclusions.includes(name)))
        : undefined,
    [names, prefs.data, enabled, manualSort]
  );

  async function change(value: Ranking) {
    if (saving || !allowed) return;
    setSaving(true);
    setProblem("");
    try {
      const next = await lab.consent(value);
      if (useAuthStore.getState().authUser?.user_id !== owner) return;
      client.setQueryData(["screen-ranking", owner], next);
      publishMemberChange(owner, "ranking");
      reset();
    } catch (error) {
      setProblem(fail(error));
      await prefs.refetch();
    } finally {
      setSaving(false);
    }
  }
  const pref = prefs.data;
  const control = (
    <Dialog.Root
      key={owner}
      open={open && allowed}
      onOpenChange={(value) => {
        if (value && !owner) {
          openGuest("登录后可以按自选和作战池的行业设置选股偏好。");
          return;
        }
        setOpen(value);
        setProblem("");
      }}
    >
      <Dialog.Trigger
        aria-label="选股偏好"
        className="desk-button"
        disabled={privateMode}
        aria-pressed={enabled && !manualSort}
        title="仅在授权后参考我的自选与作战池"
      >
        <SlidersHorizontal size={14} />
        {manualSort ? "手动排序" : enabled ? "我的偏好" : "公共排序"}
      </Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-[124] bg-black/50" />
        <Dialog.Content className="fixed left-1/2 top-1/2 z-[125] max-h-[90dvh] w-[min(450px,94vw)] -translate-x-1/2 -translate-y-1/2 space-y-4 overflow-y-auto rounded-3xl bg-panel p-5 text-xs leading-5 text-ink2 shadow-2xl">
          <div className="flex items-center justify-between">
            <Dialog.Title className="text-base font-semibold text-ink1">选股偏好</Dialog.Title>
            <Dialog.Close aria-label="关闭选股偏好" className="desk-button bg-subtle">
              <X size={16} />
            </Dialog.Close>
          </div>
          <Dialog.Description>
            授权后，在本机根据自选和作战池的行业变化调整重点和核心的显示顺序。原始结果和入选门槛保持不变。两组都有候选时，每三只至少留一只探索其他行业，直到其中一组用完。
          </Dialog.Description>
          {manualSort && (
            <button className="desk-button bg-subtle" onClick={reset}>
              取消表头排序
            </button>
          )}
          {problem && (
            <p role="status" className="text-gold">
              {problem}
            </p>
          )}
          {prefs.isError ? (
            <button className="desk-button" onClick={() => void prefs.refetch()}>
              偏好读取失败，重新读取
            </button>
          ) : !pref ? (
            <p>正在读取当前偏好…</p>
          ) : (
            <>
              <button
                role="switch"
                aria-checked={enabled}
                disabled={saving}
                onClick={() => void change({ ...pref, enabled: !enabled })}
                className="flex w-full items-center justify-between gap-2 rounded-[var(--desk-round)] bg-subtle p-4 text-left text-ink1"
              >
                {enabled ? "关闭个性化，恢复公共排序" : "允许参考我的自选与作战池"}
                <span
                  className={"relative h-5 w-9 shrink-0 rounded-full " + (enabled ? "bg-optic" : "bg-ink2")}
                >
                  <span
                    className={
                      "absolute top-[3px] size-3.5 rounded-full bg-panel " +
                      (enabled ? "right-[3px]" : "left-[3px]")
                    }
                  />
                </span>
              </button>
              {enabled && (
                <div className="space-y-2">
                  <p>
                    {names.length
                      ? "点选行业，取消后该行业不再获得优先排序。"
                      : "自选与作战池暂无可识别的行业，暂用公共排序。"}
                  </p>
                  <div className="flex flex-wrap gap-1.5">
                    {names.map((name) => {
                      const excluded = pref.exclusions.includes(name);
                      const exclusions = excluded
                        ? pref.exclusions.filter((s) => s !== name)
                        : [...pref.exclusions, name];
                      return (
                        <button
                          key={name}
                          className="desk-button bg-subtle"
                          aria-pressed={!excluded}
                          onClick={() => void change({ ...pref, exclusions })}
                          disabled={saving || exclusions.length > 40}
                        >
                          {name}
                        </button>
                      );
                    })}
                  </div>
                </div>
              )}
              <p className="text-[11px]">
                账户仅记录授权状态与排除项。关闭后恢复公共排序，清空当前排除项。历史回看始终使用公共排序。
              </p>
            </>
          )}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
  return { interests, control };
}
