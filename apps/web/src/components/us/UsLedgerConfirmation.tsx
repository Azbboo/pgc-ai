"use client";

import { useState } from "react";
import * as Dialog from "@/components/shared/ControlledDialog";
import { legBasis } from "./labReference";
import type { EditableLabLeg } from "@/lib/usLabHelpers";
import { fmtUsd, fmtSignedUsd } from "@/lib/usOptionsHelpers";
import { premiumCash, SIM_MULTIPLIER } from "./usLedgerEvidence";
import { expiryText } from "./usSession";

interface Props {
  legs: EditableLabLeg[];
  today: string;
  busy: boolean;
  issue: string;
  onConfirm: (reason: string) => void;
  onDismiss: () => void;
}

export function UsLedgerConfirmation({ legs, today, busy, issue, onConfirm, onDismiss }: Props) {
  const [reason, setReason] = useState("");
  const net = legs.reduce((sum, leg) => sum + premiumCash(leg), 0);
  return (
    <Dialog.Root open onOpenChange={(open) => !open && !busy && onDismiss()}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-40 bg-black/60 backdrop-blur-sm" />
        <Dialog.Content className="fixed left-1/2 top-1/2 z-50 max-h-[86dvh] w-[94vw] max-w-lg -translate-x-1/2 -translate-y-1/2 space-y-3 overflow-auto rounded-card bg-panel p-5 text-xs shadow-2xl">
          <Dialog.Title className="text-base font-semibold">核对模拟开仓</Dialog.Title>
          <Dialog.Description className="leading-5 text-ink2">
            仅记录各腿入场价，不向券商下单。滑杆假设不改变入场价，按每张 {SIM_MULTIPLIER} 股模拟，未扣费用。
          </Dialog.Description>
          <ol className="font-mono-num space-y-2">
            {legs.map((leg) => (
              <li key={leg.id} className="space-y-1.5 rounded-subtle bg-subtle px-3 py-2.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <b>
                    {leg.underlying} · {leg.strike} {leg.option_type === "call" ? "看涨" : "看跌"}
                  </b>
                  <span className={leg.assumed ? "text-gold" : "text-ink2"}>{legBasis(leg)}</span>
                </div>
                <div className="text-ink2">
                  {leg.expiration} · {expiryText(leg.expiration, today)} · 隐含波动率{" "}
                  {+(leg.iv * 100).toFixed(2)}%
                </div>
                <div className="flex flex-wrap items-center justify-between gap-1">
                  <span>
                    {leg.side === "BUY" ? "买入" : "卖出"} {fmtUsd(leg.entry_price)} × {leg.contracts} ×{" "}
                    {SIM_MULTIPLIER}
                  </span>
                  <b>{fmtSignedUsd(premiumCash(leg))}</b>
                </div>
              </li>
            ))}
          </ol>
          <div className="flex justify-between">
            <span>权利金净{net < 0 ? "支出" : net > 0 ? "收入" : "额"} · 美元</span>
            <strong className="font-mono-num text-base">{fmtUsd(Math.abs(net))}</strong>
          </div>
          {legs.some((leg) => leg.expiration === today) && (
            <p className="text-gold">有合约美东今日到期，请自行核对交易截止时间。到期后需手动填写结算价。</p>
          )}
          <label className="block text-ink2">
            开仓依据（可选）
            <textarea
              maxLength={250}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              rows={2}
              placeholder="什么情况会改变这次判断？"
              className="mt-1 w-full resize-none rounded-subtle bg-subtle p-2 text-ink1"
            />
          </label>
          {issue && (
            <p role="alert" className="leading-5 text-gold">
              {issue}
            </p>
          )}
          <div className="flex justify-end gap-2">
            <Dialog.Close disabled={busy} className="rounded-subtle px-3 py-2 text-ink2 hover:bg-subtle">
              继续编辑
            </Dialog.Close>
            <button
              type="button"
              disabled={busy || !Number.isFinite(net)}
              onClick={() => onConfirm(reason)}
              className="rounded-subtle bg-optic px-3 py-2 font-semibold text-[var(--control-ink)] disabled:opacity-40"
            >
              {busy ? "正在记账…" : "确认模拟开仓"}
            </button>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
