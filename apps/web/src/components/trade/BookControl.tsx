"use client";

import { useState, type FormEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import * as Dialog from "@radix-ui/react-dialog";
import { BriefcaseBusiness, Check, ChevronDown, Plus, X } from "lucide-react";
import { ApiError, request } from "@/lib/httpClient";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { publishMemberChange } from "@/hooks/useMemberChanges";
import { PortfolioSummary } from "./PortfolioSummary";
import { bookTitle, currency, type Capital, type Market } from "./capital";
import { amount, tradeTime } from "./journal";
import css from "./TradeDesk.module.css";

type Props = {
  owner: string;
  token: string;
  market: Market;
  value: string;
  onChange: (key: string) => void;
  disabled?: boolean;
};
const pages = {
  select: "切换组合",
  overview: "资产汇总",
  equity: "净资产",
  fx: "折算汇率",
  new: "新增组合",
  rename: "修改名称",
};
type Page = keyof typeof pages;

export function BookCaption({ market, id }: { market: Market; id?: string | null }) {
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const token = useAuthStore((s) => s.accessToken);
  const hidden = useTerminalStore((s) => s.privacyMode);
  const query = useQuery({
    queryKey: ["capital", owner],
    enabled: !!token && !!owner && !hidden,
    gcTime: 0,
    staleTime: 30_000,
    retry: false,
    queryFn: ({ signal }) => request<Capital>("/user/capital", { token, signal }),
  });
  if (hidden) return null;
  const here = query.data?.books.find((b) => b.market === market && b.book_id === (id ?? "main"));
  return <span className="block break-all text-optic">{here ? bookTitle(here) : "正在核对账户…"}</span>;
}

export function BookControl(props: Props) {
  const { owner, token, market, value, onChange, disabled } = props;
  const queryKey = ["capital", owner];
  const cache = useQueryClient();
  const toast = useTerminalStore((s) => s.pushToast);
  const [open, setOpen] = useState(false);
  const [page, setPage] = useState<Page>("select");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const query = useQuery({
    queryKey,
    retry: false,
    gcTime: 0,
    staleTime: 30_000,
    queryFn: ({ signal }) => request<Capital>("/user/capital", { token, signal }),
  });
  const data = query.data;
  const books = data?.books.filter((b) => b.market === market);
  const here = books?.find((b) => b.book_id === value);
  const fx = data?.exchange;
  function change(next: Page) {
    setPage(next);
    setError("");
  }
  function choose(id: string) {
    setOpen(false);
    if (value !== id) onChange(id);
  }
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!data || !here || saving || query.isError) return;
    const fields = Object.fromEntries(new FormData(e.currentTarget));
    const event =
      page === "fx"
        ? { kind: "fx", ...fields, cny_per_usd: fields.cny_per_usd || null }
        : page === "equity"
          ? { kind: "equity", market, book_id: value, ...fields, equity: fields.equity || null }
          : { kind: "book", market, book_id: page === "rename" ? value : null, ...fields };
    setSaving(true);
    setError("");
    try {
      const next = await request<Capital>("/user/capital", {
        token,
        method: "POST",
        body: JSON.stringify({ event, revision: data.revision }),
      });
      if (owner !== useAuthStore.getState().authUser?.user_id) return;
      await cache.cancelQueries({ queryKey });
      if (owner !== useAuthStore.getState().authUser?.user_id) return;
      cache.setQueryData<Capital>(queryKey, (old) => (old && old.revision > next.revision ? old : next));
      void cache.invalidateQueries({ queryKey: ["capital-balance", owner] });
      publishMemberChange(owner, "journal");
      toast({ title: page === "new" ? "组合已新增，可点选切换" : "账户资料已保存", tone: "success" });
      change(page === "fx" ? "overview" : "select");
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        await query.refetch();
        setError(err.message);
      } else setError("请核对名称、日期和金额，稍后再保存。");
    } finally {
      setSaving(false);
    }
  }
  const today = tradeTime().slice(0, 10);
  return (
    <Dialog.Root
      open={open}
      onOpenChange={(v) => {
        if (!saving) {
          setOpen(v);
          if (v) change("select");
        }
      }}
    >
      <Dialog.Trigger
        disabled={disabled}
        aria-label="账户与组合"
        title={bookTitle(here)}
        className="inline-flex h-8 min-w-8 items-center justify-center gap-1.5 rounded-lg bg-subtle px-2 text-xs hover:text-optic"
      >
        <BriefcaseBusiness size={14} />
        <span className="hidden max-w-48 truncate sm:block">{bookTitle(here)}</span>
        <ChevronDown size={13} className="hidden sm:block" />
      </Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-[126] bg-black/50" />
        <Dialog.Content className="pgc-pop-in fixed left-1/2 top-1/2 z-[127] flex max-h-[92dvh] w-[min(690px,95vw)] -translate-x-1/2 -translate-y-1/2 flex-col gap-3 rounded-2xl bg-panel p-4 text-xs leading-5 text-ink1 shadow-2xl sm:p-5">
          <div className="flex shrink-0 items-center justify-between">
            <Dialog.Title className="text-[15px] font-semibold">账户与组合</Dialog.Title>
            <Dialog.Close className="desk-button" aria-label="关闭账户与组合" disabled={saving}>
              <X size={16} />
            </Dialog.Close>
          </div>
          <Dialog.Description className="sr-only">
            选择实盘账本，核对持仓估值或填写净资产和汇率
          </Dialog.Description>
          <nav aria-label="管理账户" className={css.segments + " w-fit max-w-full shrink-0 flex-wrap"}>
            {(["select", "overview", "equity", "fx"] as const).map((k) => (
              <button
                key={k}
                disabled={saving}
                onClick={() => change(k)}
                aria-pressed={k === page || (k === "select" && ["new", "rename"].includes(page))}
              >
                {pages[k]}
              </button>
            ))}
          </nav>
          <div className="min-h-0 overflow-y-auto overscroll-contain">
            {query.isError ? (
              <button className={css.secondary} onClick={() => void query.refetch()}>
                读取失败，重新读取
              </button>
            ) : !here ? (
              <p role="status">{data ? "未找到该账户组合" : "正在读取…"}</p>
            ) : page === "overview" ? (
              <PortfolioSummary owner={owner} token={token} />
            ) : page === "select" ? (
              <>
                <p className="mb-3 text-ink2">
                  {market === "CN_A" ? "A股 · 人民币" : "美股 · 美元"} ·
                  各组合单独记账，切换后会清空未提交的录入内容。
                </p>
                <div className="space-y-1">
                  {books?.map((b) => (
                    <button
                      key={b.book_id}
                      onClick={() => choose(b.book_id)}
                      aria-pressed={value === b.book_id}
                      className="flex w-full flex-wrap items-center gap-x-3 rounded-xl px-3 py-3 text-left hover:bg-subtle aria-pressed:bg-optic/10"
                    >
                      <span className="break-all font-semibold">{bookTitle(b)}</span>
                      <span className="text-ink2">
                        {b.equity ? (
                          <>
                            {b.equity_day} · 净资产{" "}
                            <span className="font-mono">{amount(Number(b.equity))}</span>
                          </>
                        ) : (
                          "未登记净资产"
                        )}
                      </span>
                      {value === b.book_id && <Check size={16} className="ml-auto text-optic" />}
                    </button>
                  ))}
                </div>
                <div className="mt-3 flex gap-2">
                  <button className={css.secondary} onClick={() => change("new")}>
                    <Plus size={14} />
                    新增组合
                  </button>
                  <button className={css.secondary} onClick={() => change("rename")}>
                    修改当前名称
                  </button>
                </div>
              </>
            ) : (
              <form onSubmit={submit} key={page + value + data?.revision} className="space-y-3">
                <h3 className="font-medium">
                  {pages[page]}
                  {page !== "fx" && page !== "new" && " · " + bookTitle(here)}
                </h3>
                {page === "fx" || page === "equity" ? (
                  <>
                    <div className="grid gap-2 sm:grid-cols-2">
                      <label className={css.field}>
                        数据日期
                        <input
                          type="date"
                          className="font-mono"
                          max={today}
                          name="as_of"
                          required
                          defaultValue={(page === "fx" ? fx?.as_of : here.equity_day) ?? ""}
                        />
                      </label>
                      {page === "fx" ? (
                        <label className={css.field}>
                          每美元兑换人民币
                          <input
                            type="number"
                            name="cny_per_usd"
                            inputMode="decimal"
                            min="0.00000001"
                            max="1000"
                            step="0.00000001"
                            defaultValue={fx?.cny_per_usd ?? ""}
                            required={!fx}
                          />
                        </label>
                      ) : (
                        <label className={css.field}>
                          组合净资产（{currency[here.currency]}）
                          <input
                            type="number"
                            name="equity"
                            min="0.01"
                            max="1000000000000"
                            step="0.01"
                            inputMode="decimal"
                            defaultValue={here.equity ?? ""}
                            required={!here.equity}
                          />
                        </label>
                      )}
                    </div>
                    {page === "fx" && (
                      <label className={css.field}>
                        汇率来源
                        <input name="source" required maxLength={80} defaultValue={fx?.source ?? ""} />
                      </label>
                    )}
                    <p className="text-ink2">
                      {page === "equity"
                        ? "只填分配给该组合的净资产，避免重复计算同一账户的资金。"
                        : "仅用于资产汇总中的折算对照。"}
                      {(page === "fx" ? !!fx : !!here.equity) && "清空数值后保存可移除当前记录。"}
                    </p>
                  </>
                ) : (
                  <div className="grid gap-2 sm:grid-cols-2">
                    <label className={css.field}>
                      账户名称
                      <input name="account_name" required maxLength={32} defaultValue={here.account_name} />
                    </label>
                    <label className={css.field}>
                      组合名称
                      <input
                        name="portfolio"
                        required
                        maxLength={32}
                        defaultValue={page === "new" ? "" : here.portfolio}
                      />
                    </label>
                  </div>
                )}
                <div className="flex items-center gap-2">
                  <button
                    className={css.secondary}
                    type="button"
                    disabled={saving}
                    onClick={() => change("select")}
                  >
                    返回
                  </button>
                  <button className={css.primary} disabled={saving}>
                    {saving ? "保存中…" : "保存" + pages[page]}
                  </button>
                </div>
              </form>
            )}
            {error && (
              <p role="alert" className="mt-2 text-gold">
                {error}
              </p>
            )}
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
