"use client";

import { EyeOff } from "lucide-react";
import { useTerminalStore } from "@/stores/useTerminalStore";

export function UsLedgerPrivacy() {
  const togglePrivacy = useTerminalStore((s) => s.togglePrivacyMode);
  return (
    <div className="flex h-full min-h-32 flex-col items-center justify-center gap-3 p-4 text-center text-xs">
      <EyeOff size={18} className="text-ink2" />
      <p>隐私模式已隐藏个人持仓、盈亏与复盘笔记。</p>
      <button type="button" className="rounded-subtle bg-optic/15 px-3 py-2 font-medium text-optic hover:bg-optic/25"
        onClick={togglePrivacy}>关闭隐私模式并查看账本</button>
    </div>
  );
}
